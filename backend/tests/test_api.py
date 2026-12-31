"""Integration tests use only the separate Compose test service."""

import json
import logging
import os
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from redis import Redis
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.schema import CreateSchema, DropSchema

from app import main
from app.cache import StatsCache
from app.database import ROOT, Action, database_url, make_engine
from app.detection import analyze
from app.detection.parser import MAX_BYTES
from app.main import create_app

SCANS = "/api/v1/scans"
ACTIONS = "/api/v1/actions"
STATS = "/api/v1/stats"


@pytest.fixture(autouse=True)
def disable_cache(monkeypatch):
    # Never share keys with a developer's running application.
    monkeypatch.setenv("CACHE_HOST", "")


@pytest.fixture
def valkey(disable_cache, monkeypatch):
    port = os.getenv("TEST_CACHE_PORT")
    if not port:
        pytest.skip("Set TEST_CACHE_PORT to run local Valkey integration tests")
    monkeypatch.setenv("CACHE_HOST", "127.0.0.1")
    monkeypatch.setenv("CACHE_PORT", port)
    monkeypatch.setenv("CACHE_TTL", "30")
    monkeypatch.setattr(StatsCache, "key", "test:" + uuid4().hex)
    with Redis(host="127.0.0.1", port=int(port), socket_timeout=1) as local:
        try:
            yield local
        finally:
            local.delete(StatsCache.key)


@pytest.fixture
def database() -> Iterator[Engine]:
    engine = make_engine(database_url(test=True))
    schema = "test_" + uuid4().hex
    with engine.begin() as connection:
        assert connection.scalar(text("SELECT current_database()")) == "phishtrace_test"
        connection.execute(CreateSchema(schema))

    @event.listens_for(engine, "begin")
    def select_schema(connection):
        connection.exec_driver_sql(f"SET LOCAL search_path TO {schema}")

    try:
        with engine.begin() as connection:
            config = Config(str(ROOT / "backend/alembic.ini"))
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        yield engine
    finally:
        # Only the new, randomly named test schema belongs to this test.
        event.remove(engine, "begin", select_schema)
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()


@pytest.fixture
def client(database: Engine) -> Iterator[TestClient]:
    with TestClient(create_app(database)) as api:
        yield api


def upload(client: TestClient, raw: bytes, name: str = "test.txt"):
    return client.post(SCANS, files={"file": (name, raw, "application/octet-stream")})


def test_persistence_and_actions(database: Engine, samples: Path):
    raw = (samples / "combined.eml").read_bytes()
    expected = analyze(raw)
    with TestClient(create_app(database)) as first:
        response = upload(first, raw, "message.EML")
        assert response.status_code == 201
        report = response.json()
        assert report["created_at"].endswith("Z")
        assert report["duration_ms"] >= 0
        assert report["engine_version"] == expected.engine_version
        assert report["score"] == sum(f["points"] for f in report["findings"]) == expected.score
        assert report["limitations"] == list(expected.limitations)
        assert [f["rule_id"] for f in report["findings"]] == [f.rule_id for f in expected.findings]

    database.dispose()
    with TestClient(create_app(database)) as second:
        read = second.get(f"{SCANS}/{report['id']}")
        preview = {item["rule_id"]: item["evidence"] for item in report["findings"]}
        assert preview["CREDENTIALS"] == "enter your password"
        assert preview["EXECUTABLE"] == "File extension [.]exe"
        assert preview["IP_LINK"] == "IPv4 literal"
        assert preview["LOOKALIKE"] is None
        notes = {item["rule_id"]: item["scoring_note"] for item in report["findings"]}
        assert "30-point Sender limit" in notes["DISPLAY_NAME"]
        assert "overall score" in notes["CREDENTIAL_PRESSURE"]
        assert notes["LOOKALIKE"] is None
        assert read.json() == report | {
            "findings": [item | {"evidence": None} for item in report["findings"]]
        }
        events = second.get(ACTIONS).json()["items"]
        assert [item["event"] for item in events] == ["report_viewed", "scan_created"]
        assert all(item["scan_id"] == report["id"] for item in events)
        assert events[0]["request_id"] == read.headers["X-Request-ID"]
        assert events[1]["request_id"] == response.headers["X-Request-ID"]
        assert events[0]["request_id"] != events[1]["request_id"]


@pytest.mark.parametrize(("name", "body", "status"), [
    ("email.exe", b"hello", 415),
    ("empty.txt", b"", 422),
    ("binary.txt", b"\x00", 422),
    ("broken.eml", b"Content-Type: multipart/mixed; boundary=x\n\nmissing", 422),
    ("oversize.txt", b"a" * (MAX_BYTES + 1), 413),
])
def test_invalid_upload(client: TestClient, name: str, body: bytes, status: int):
    response = upload(client, body, name)
    assert response.status_code == status
    assert response.json()["request_id"] == response.headers["X-Request-ID"]
    assert client.get(SCANS).json()["total"] == client.get(ACTIONS).json()["total"] == 0


def test_streamed_limit_and_bad_forms(client: TestClient):
    headers = {"Content-Type": "multipart/form-data; boundary=test"}

    def chunks():
        yield b'--test\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n\r\n'
        yield b"x" * MAX_BYTES
        yield b"x"
        yield b"\r\n--test--\r\n"

    assert client.post(SCANS, content=chunks(), headers=headers).status_code == 413
    assert client.post(SCANS, content=b"bad").status_code == 415
    assert client.post(SCANS, files={"other": ("a.txt", b"hello")}).status_code == 400
    assert client.post(SCANS, files={"file": ("a.txt", b"a"), "extra": ("b.txt", b"b")}).status_code == 400


def test_history_and_filters(client: TestClient):
    ids = [upload(client, raw).json()["id"] for raw in (b"Hello", b"Urgent", b"http://192.0.2.1")]
    for path, key in [(SCANS, "id"), (ACTIONS, "scan_id")]:
        first = client.get(path, params={"page_size": 2}).json()
        second = client.get(path, params={"page_size": 2, "page": 2}).json()
        assert first["total"] == second["total"] == 3
        assert [row[key] for row in first["items"] + second["items"]] == ids[::-1]
    low = client.get(SCANS, params={"classification": "Low"}).json()
    assert low["total"] == 2
    assert all(row["classification"] == "Low" and "findings" not in row for row in low["items"])
    assert client.get(SCANS + "?classification=High").json()["items"] == []


def test_unknown_and_invalid_requests(client: TestClient):
    assert client.get(f"{SCANS}/{uuid4()}").status_code == 404
    for path in [SCANS + "/invalid", SCANS + "?page=0", SCANS + "?classification=unknown",
                 ACTIONS + "?page_size=101"]:
        response = client.get(path)
        assert response.status_code == 422
        assert set(response.json()) == {"message", "code", "request_id"}
    assert client.get(ACTIONS).json()["total"] == 0


def test_event_constraint_failure_rolls_back_scan(client: TestClient):
    def violate_constraint(mapper, connection, action):
        action.event = "invalid"

    event.listen(Action, "before_insert", violate_constraint)
    try:
        response = upload(client, b"hello")
        assert response.status_code == 500
        assert response.json()["code"] == "internal_error"
        assert "INSERT" not in response.text
        assert response.json()["request_id"] == response.headers["X-Request-ID"]
    finally:
        event.remove(Action, "before_insert", violate_constraint)
    assert client.get(SCANS).json()["total"] == 0
    assert client.get(ACTIONS).json()["total"] == 0


def test_health_and_docs(client: TestClient):
    for path in ("/health/live", "/health/ready", "/docs"):
        assert client.get(path).status_code == 200
    operation = client.get("/openapi.json").json()["paths"][SCANS]["post"]
    assert "multipart/form-data" in operation["requestBody"]["content"]


def test_database_unavailable(caplog):
    engine = make_engine(database_url(test=True).set(port=1))
    with TestClient(create_app(engine)) as api:
        assert api.get("/health/live").status_code == 200
        responses = [
            api.get("/health/ready"), api.get("/api/v1/stats"), api.get(SCANS), api.get(ACTIONS),
            api.get(f"{SCANS}/{uuid4()}"), upload(api, b"hello"),
        ]
        for response in responses:
            assert response.status_code == 503
            assert response.json()["code"] == "database_unavailable"
            assert "postgres" not in response.text
            assert response.json()["request_id"] == response.headers["X-Request-ID"]
        errors = [json.loads(row.message) for row in caplog.records
                  if row.name == "phishtrace" and row.levelno == logging.ERROR]
        assert [entry["request_id"] for entry in errors] == [
            response.headers["X-Request-ID"] for response in responses
        ]
        assert all(entry["status"] == 503 for entry in errors)
    assert engine.url.password not in caplog.text
    engine.dispose()


def test_readiness_deadline_does_not_affect_liveness(client: TestClient, monkeypatch):
    monkeypatch.setattr("app.main.READINESS_SECONDS", 0.02)
    monkeypatch.setattr("app.main.check_database", lambda engine: time.sleep(0.25))
    assert client.get("/health/ready").status_code == 503
    assert client.get("/health/live").status_code == 200


def test_invalid_parameters_are_not_echoed(client: TestClient, caplog):
    caplog.set_level(logging.INFO, logger="phishtrace")
    response = client.get(SCANS + "?classification=private-value")
    assert response.status_code == 422
    assert "private-value" not in response.text
    assert all("private-value" not in row.message for row in caplog.records if row.name == "phishtrace")


def test_privacy_and_logs(database: Engine, client: TestClient, caplog):
    caplog.set_level(logging.INFO, logger="phishtrace")
    raw = (b"From: private-user@hidden.example\nReply-To: desk@example.net\n"
           b"Subject: confidential\n\nEnter your password secret123. See http://192.0.2.99/private-key")
    response = upload(client, raw, "private-file.txt")
    assert response.status_code == 201
    report = response.json()
    previews = {f["rule_id"]: f["evidence"] for f in report["findings"]}
    assert previews["REPLY_TO"] is None
    assert previews["CREDENTIALS"] == "enter your password"
    assert previews["IP_LINK"] == "IPv4 literal"
    assert response.headers["Cache-Control"] == "no-store"
    history = client.get(f"{SCANS}/{report['id']}")
    assert all(item["evidence"] is None for item in history.json()["findings"])
    record = next(json.loads(row.message) for row in caplog.records if row.name == "phishtrace")
    assert UUID(record["request_id"]) == UUID(response.headers["X-Request-ID"])
    assert record["scan_id"] == report["id"]
    assert record["status"] == 201 and record["level"] == "INFO"
    assert record["event"] == "scan_created"
    assert record["timestamp"].endswith("+00:00") and record["duration_ms"] >= 0
    with database.connect() as connection:
        stored = connection.scalar(text("SELECT row_to_json(scans)::text FROM scans"))
        assert all("evidence" not in item for item in json.loads(stored)["findings"])
        actions = connection.scalar(text("SELECT json_agg(actions)::text FROM actions"))
    for preview in ("enter your password", "IPv4 literal"):
        assert preview not in stored + actions + caplog.text
    for sensitive in ("private-user", "secret123", "hidden", "confidential", "private-key", "private-file",
                      "192[.]0", "192.0", database.url.password):
        assert sensitive not in stored + actions + caplog.text + response.text + history.text


def test_independent_instances_share_history(database: Engine, client: TestClient):
    with database.connect() as connection:
        schema = connection.scalar(text("SELECT current_schema()"))
    other = make_engine(database.url)

    @event.listens_for(other, "begin")
    def select_schema(connection):
        connection.exec_driver_sql(f"SET LOCAL search_path TO {schema}")

    try:
        with TestClient(create_app(other)) as peer:
            created = upload(client, b"See https://[2001:db8::1]/private")
            assert created.json()["findings"][0]["evidence"] == "IPv6 literal"
            scan_id = created.json()["id"]
            viewed = peer.get(f"{SCANS}/{scan_id}")
            assert viewed.json()["findings"][0]["evidence"] is None
            events = client.get(ACTIONS).json()["items"]
            assert [item["request_id"] for item in events] == [
                viewed.headers["X-Request-ID"], created.headers["X-Request-ID"]
            ]
    finally:
        other.dispose()


def test_isolated_database_ignores_deployment_overrides(monkeypatch):
    monkeypatch.setenv("DB_HOST", "writer.example")
    monkeypatch.setenv("DB_PORT", "5432")
    monkeypatch.setenv("DB_NAME", "reports")
    monkeypatch.setenv("DB_USER", "api")
    deployment = database_url()
    assert (deployment.host, deployment.port) == ("writer.example", 5432)
    assert (deployment.database, deployment.username) == ("reports", "api")
    local = database_url(test=True)
    assert local.host == "127.0.0.1"
    assert local.database == local.username == "phishtrace_test"


def test_migration_round_trip(database: Engine):
    with database.begin() as connection:
        config = Config(str(ROOT / "backend/alembic.ini"))
        config.attributes["connection"] = connection
        command.downgrade(config, "base")
        assert connection.scalar(text("SELECT to_regclass('scans')")) is None
        assert connection.scalar(text("SELECT to_regclass('actions')")) is None
        command.upgrade(config, "head")
        command.upgrade(config, "head")
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0001"


def stats_logs(caplog):
    records = (json.loads(row.message) for row in caplog.records if row.name == "phishtrace")
    return [record for record in records if record["route"] == STATS]


def test_empty_stats(client: TestClient, caplog):
    response = client.get("/api/v1/stats")
    assert response.status_code == 200
    assert response.json() == {
        "total": 0, "average_duration_ms": None, "engine_version": analyze(b"hello").engine_version,
        "counts": {"Low": 0, "Medium": 0, "High": 0, "Critical": 0},
    }
    assert stats_logs(caplog)[0]["cache_status"] == "disabled"


def test_shared_stats_and_invalidation(database, valkey, caplog):
    with TestClient(create_app(database)) as first, TestClient(create_app(database)) as second:
        assert first.get(STATS).json()["total"] == 0
        assert second.get(STATS).json()["total"] == 0
        assert upload(second, b"Private test content").status_code == 201
        assert valkey.get(StatsCache.key) is None
        result = first.get(STATS).json()
        assert result["total"] == 1
        assert json.loads(valkey.get(StatsCache.key)) == result == second.get(STATS).json()
        assert "Private test content" not in caplog.text
        assert 0 < valkey.ttl(StatsCache.key) <= 30
    assert [(r["cache_status"], r["db_aggregations"]) for r in stats_logs(caplog)] == [
        ("miss", 1), ("hit", 0), ("miss", 1), ("hit", 0),
    ]


def test_stats_expire(database, valkey, monkeypatch, caplog):
    monkeypatch.setenv("CACHE_TTL", "1")
    with TestClient(create_app(database)) as api:
        assert api.get(STATS).status_code == 200
        assert 0 < valkey.pttl(StatsCache.key) <= 1000
        time.sleep(1.1)
        assert api.get(STATS).status_code == 200
        assert [r["cache_status"] for r in stats_logs(caplog)] == ["miss", "miss"]


def test_rollback_preserves_warm_stats(database, valkey, caplog):
    def invalid_event(mapper, connection, action):
        action.event = "invalid"

    with TestClient(create_app(database)) as api:
        assert api.get(STATS).status_code == 200
        event.listen(Action, "before_insert", invalid_event)
        try:
            assert upload(api, b"hello").status_code == 500
        finally:
            event.remove(Action, "before_insert", invalid_event)
        assert api.get(STATS).json()["total"] == 0
        assert stats_logs(caplog)[-1]["cache_status"] == "hit"


def test_late_query_cannot_publish_after_commit(database, valkey, monkeypatch):
    queried, resume = Event(), Event()
    aggregate = main.aggregate_stats

    def delayed(request):
        result = aggregate(request)
        queried.set()
        assert resume.wait(5)
        return result

    monkeypatch.setattr(main, "aggregate_stats", delayed)
    with TestClient(create_app(database)) as api, ThreadPoolExecutor(1) as worker:
        pending = worker.submit(api.get, STATS)
        try:
            assert queried.wait(5)
            assert upload(api, b"hello").status_code == 201
        finally:
            resume.set()
        assert pending.result().json()["total"] == 0
        assert api.get(STATS).json()["total"] == 1


def test_unavailable_cache(database, monkeypatch, caplog):
    monkeypatch.setenv("CACHE_HOST", "127.0.0.1")
    monkeypatch.setenv("CACHE_PORT", "1")
    with TestClient(create_app(database)) as api:
        assert api.get("/health/ready").status_code == 200
        assert upload(api, b"hello").status_code == 201
        assert api.get(STATS).json()["total"] == 1
    record = stats_logs(caplog)[0]
    assert record["cache_status"] == "unavailable" and record["db_aggregations"] == 1
    assert record["cache_lookup_ms"] >= 0


def test_unreachable_tls_primary(database, monkeypatch, tmp_path, caplog):
    login = tmp_path / "login"
    login.write_text("synthetic-test-value")
    monkeypatch.setenv("CACHE_HOST", "127.0.0.2")
    monkeypatch.setenv("CACHE_PORT", "1")
    monkeypatch.setenv("CACHE_USER", "testuser")
    monkeypatch.setenv("CACHE_PASSWORD_FILE", str(login))
    with TestClient(create_app(database)) as api:
        assert api.get(STATS).status_code == 200
        assert api.get("/health/ready").status_code == 200
        assert stats_logs(caplog)[0]["cache_status"] == "unavailable"
        assert login.read_text() not in caplog.text


def test_stats_cover_all_scans(client: TestClient, samples: Path):
    reports = [
        upload(client, (samples / name).read_bytes(), name).json()
        for name in ("combined.eml", "combined.eml", "credentials.txt", "ip-link.txt", "business.txt")
    ]
    stats = client.get("/api/v1/stats").json()
    assert stats["total"] == len(reports)
    assert stats["counts"] == {"Low": 1, "Medium": 1, "High": 1, "Critical": 2}
    assert stats["average_duration_ms"] == pytest.approx(
        sum(item["duration_ms"] for item in reports) / len(reports)
    )
    assert client.get(ACTIONS).json()["total"] == len(reports)


def test_scan_search_before_pagination(client: TestClient):
    first = upload(client, b"Hello").json()["id"]
    upload(client, b"http://192.0.2.1")
    assert client.get(SCANS, params={"page_size": 1}).json()["items"][0]["id"] != first
    for prefix in (first, first[:8].upper(), first[:13], first.replace("-", "")):
        params = {"scan_id": prefix, "page_size": 1, "classification": "Low"}
        page = client.get(SCANS, params=params).json()
        assert page["total"] == 1 and page["items"][0]["id"] == first
        assert client.get(SCANS, params=params | {"page": 2}).json()["items"] == []
        assert client.get(SCANS, params=params | {"classification": "High"}).json()["total"] == 0
    assert client.get(ACTIONS).json()["total"] == 2


@pytest.mark.parametrize("prefix", ["", "-", "ab-cd", "a" * 33, "%", "x' OR 1=1"])
def test_invalid_scan_prefix(client: TestClient, prefix: str):
    response = client.get(SCANS, params={"scan_id": prefix})
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_input"


def test_readiness_reports_running_engine(client: TestClient):
    assert client.get("/health/ready").json() == {
        "status": "ready", "engine_version": analyze(b"hello").engine_version,
    }


def test_production_routes_and_cache(database: Engine, tmp_path: Path, monkeypatch):
    static = tmp_path / "static"
    assets = static / "assets"
    assets.mkdir(parents=True)
    (static / "index.html").write_text("<html>Dashboard</html>")
    (static / "mark.svg").write_text("<svg/>")
    (assets / "index-12345678.js").write_text("export {}")
    monkeypatch.setattr("app.main.ROOT", tmp_path)
    monkeypatch.setenv("API_DOCS", "false")
    with TestClient(create_app(database)) as api:
        for path in ("/", "/index.html", "/mark.svg"):
            response = api.get(path)
            assert response.status_code == 200
            assert response.headers["Cache-Control"] == "no-cache"
        asset = api.get("/assets/index-12345678.js")
        assert asset.status_code == 200
        assert "immutable" in asset.headers["Cache-Control"]
        for path in ("/api/v1/missing", "/health/missing", "/assets/missing.js",
                     "/docs", "/redoc", "/openapi.json", "/missing.css"):
            response = api.get(path)
            assert response.status_code == 404
            assert response.headers["Cache-Control"] == "no-store"
            assert response.json()["request_id"] == response.headers["X-Request-ID"]
        for path in (SCANS, ACTIONS, "/health/ready", "/api/v1/stats"):
            assert api.get(path).headers["Cache-Control"] == "no-store"


def test_runtime_password_file_is_separate_from_local_test_config(tmp_path, monkeypatch):
    path = tmp_path / "password"
    path.write_text("from-file\n")
    monkeypatch.setenv("POSTGRES_PASSWORD_FILE", str(path))
    monkeypatch.setenv("POSTGRES_PASSWORD", "local-only")
    assert database_url().password == "from-file"
    assert database_url(test=True).password == "local-only"
    path.write_text("")
    with pytest.raises(RuntimeError):
        database_url()
