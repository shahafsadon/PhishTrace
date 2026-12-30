"""Operator-only migration through an established loopback SSM tunnel."""
import argparse
import json
from pathlib import Path
import secrets
import subprocess
import sys

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, text
from sqlalchemy.engine import Connection
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
RUNTIME = "phishtrace_runtime"
REGION = "eu-north-1"


def migrate(connection: Connection, new_password: str | None) -> None:
    """Run schema changes under a non-login owner. The application never owns tables."""
    for role, kind in (("phishtrace_migrator", "NOLOGIN"), (RUNTIME, "LOGIN")):
        exists = connection.scalar(text("SELECT 1 FROM pg_roles WHERE rolname=:name"), {"name": role})
        if not exists:
            # Only fixed role names and attributes from the tuple above enter DDL.
            connection.exec_driver_sql(f"CREATE ROLE {role} {kind}")
    if new_password:
        # libpq creates a SCRAM verifier locally. Do not send plaintext in SQL.
        driver = connection.connection.driver_connection
        verifier = driver.pgconn.encrypt_password(
            new_password.encode(), RUNTIME.encode(), b"scram-sha-256"
        ).decode("ascii")
        from psycopg import sql
        with driver.cursor() as cursor:
            cursor.execute(sql.SQL("ALTER ROLE phishtrace_runtime PASSWORD {}").format(sql.Literal(verifier)))

    connection.exec_driver_sql("GRANT phishtrace_migrator TO CURRENT_USER WITH SET TRUE")
    connection.exec_driver_sql("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    connection.exec_driver_sql("GRANT CONNECT ON DATABASE phishtrace TO phishtrace_runtime")
    connection.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS phishtrace AUTHORIZATION phishtrace_migrator")
    connection.exec_driver_sql(
        "ALTER ROLE phishtrace_runtime IN DATABASE phishtrace SET search_path = phishtrace"
    )
    connection.exec_driver_sql("SET LOCAL ROLE phishtrace_migrator")
    connection.exec_driver_sql("SET LOCAL search_path = phishtrace")
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
    command.current(config, check_heads=True)
    connection.exec_driver_sql("GRANT USAGE ON SCHEMA phishtrace TO phishtrace_runtime")
    connection.exec_driver_sql("GRANT SELECT, INSERT ON scans, actions TO phishtrace_runtime")


def initialize(url: URL, store, secret_id: str) -> None:
    engine = create_engine(url, hide_parameters=True, poolclass=NullPool)
    # A session lock protects the gap between commit and secret publication.
    # NullPool closes the physical session on exit, including error paths.
    with engine.connect() as admin:
        if not admin.scalar(text("SELECT pg_try_advisory_lock(505004)")):
            raise RuntimeError("Another migration is running")
        admin.commit()
        versions = store.describe_secret(SecretId=secret_id).get("VersionIdsToStages", {})
        if versions:
            value = json.loads(store.get_secret_value(SecretId=secret_id)["SecretString"])
            if value["username"] != RUNTIME:
                raise ValueError("Unexpected runtime role")
            password = value["password"]
        else:
            password = secrets.token_urlsafe(36)
        with admin.begin():
            migrate(admin, None if versions else password)

        runtime_url = url.set(username=RUNTIME, password=password)
        with create_engine(runtime_url, hide_parameters=True, poolclass=NullPool).connect() as runtime:
            runtime.exec_driver_sql("SELECT id FROM scans LIMIT 0")
            runtime.exec_driver_sql("SELECT id FROM actions LIMIT 0")
            # Recheck existing roles on retries before handing credentials to the fleet.
            if runtime.scalar(text("""
                SELECT has_schema_privilege('phishtrace', 'CREATE')
                    OR pg_has_role('phishtrace_migrator', 'MEMBER')
                    OR EXISTS (
                        SELECT 1 FROM (VALUES ('scans'), ('actions')) AS t(table_name)
                        WHERE NOT has_table_privilege(table_name, 'INSERT')
                           OR has_table_privilege(table_name, 'UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')
                    )
            """)):
                raise RuntimeError("Unexpected runtime grants")

        if not versions:
            store.put_secret_value(
                SecretId=secret_id,
                SecretString=json.dumps({"username": RUNTIME, "password": password}),
            )


def main() -> None:
    import boto3

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ca", required=True, type=Path)
    parser.add_argument("--port", default=15432, type=int)
    args = parser.parse_args()
    metadata = json.loads(subprocess.check_output(
        ["terraform", "output", "-json", "database"], cwd=ROOT / "infra/foundation"
    ))
    session = boto3.Session(profile_name="phishtrace", region_name=REGION)
    rds = session.client("rds").describe_db_instances(
        DBInstanceIdentifier="phishtrace-demo-postgres"
    )["DBInstances"][0]
    secret_prefix = rds["DBInstanceArn"].split(":db:")[0].replace(":rds:", ":secretsmanager:")
    if (
        rds["Endpoint"]["Address"] != metadata["host"]
        or rds["DBName"] != metadata["name"] or metadata["name"] != "phishtrace"
        or not (metadata["runtime_secret_arn"] or "").startswith(
            f"{secret_prefix}:secret:phishtrace-demo-runtime-"
        )
    ):
        raise RuntimeError("Check foundation state and AWS profile")
    store = session.client("secretsmanager")
    admin = json.loads(store.get_secret_value(
        SecretId=rds["MasterUserSecret"]["SecretArn"]
    )["SecretString"])
    # Connect through the tunnel while validating the real RDS DNS name.
    url = URL.create(
        "postgresql+psycopg", username=admin["username"], password=admin["password"],
        database=metadata["name"], host=metadata["host"], port=args.port,
        query={"hostaddr": "127.0.0.1", "sslmode": "verify-full",
               "sslrootcert": str(args.ca.resolve(strict=True)), "connect_timeout": "10"},
    )
    initialize(url, store, metadata["runtime_secret_arn"])
    print("Database revision and restricted runtime login verified.")


if __name__ == "__main__":
    sys.path.insert(0, str(BACKEND))
    try:
        main()
    except Exception as error:
        # SDK and SQL exception strings may contain sensitive connection details.
        sys.exit(f"Initialization failed ({type(error).__name__}). Check profile, tunnel, CA and grants.")
