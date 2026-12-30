"""PostgreSQL configuration and shared persistent records."""

import os
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from dotenv import load_dotenv
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, URL, create_engine, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROOT = Path(__file__).resolve().parents[2]


def database_url(*, test: bool = False) -> URL:
    load_dotenv(ROOT / ".env")
    password_file = None if test else os.getenv("POSTGRES_PASSWORD_FILE")
    password = (
        Path(password_file).read_text(encoding="utf-8").rstrip("\r\n")
        if password_file else os.getenv("POSTGRES_PASSWORD")
    )
    if not password:
        raise RuntimeError("Provide a non-empty PostgreSQL password.")
    name = "phishtrace_test" if test else os.getenv("DB_NAME", "phishtrace")
    user = name if test else os.getenv("DB_USER", "phishtrace")
    return URL.create(
        "postgresql+psycopg", username=user, password=password, database=name,
        host="127.0.0.1" if test else os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("TEST_DB_PORT", "55433") if test else os.getenv("DB_PORT", "55432")),
    )


def make_engine(url: URL) -> Engine:
    return create_engine(
        url, pool_pre_ping=True, pool_timeout=2, pool_size=4, max_overflow=2,
        hide_parameters=True,
        connect_args={"connect_timeout": 2, "options": "-c statement_timeout=3000 -c timezone=UTC"},
    )


class Base(DeclarativeBase):
    pass


class Scan(Base):
    __tablename__ = "scans"
    __table_args__ = (
        CheckConstraint("score BETWEEN 0 AND 100", name="valid_score"),
        CheckConstraint("classification IN ('Low','Medium','High','Critical')", name="valid_band"),
        CheckConstraint("duration_ms >= 0", name="valid_duration"),
        Index("ix_scans_time", "created_at", "id"),
        Index("ix_scans_band_time", "classification", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    score: Mapped[int]
    classification: Mapped[str]
    summary: Mapped[str] = mapped_column(Text)
    engine_version: Mapped[str]
    duration_ms: Mapped[int]
    findings: Mapped[list[dict[str, str | int]]] = mapped_column(JSONB)
    limitations: Mapped[list[str]] = mapped_column(JSONB)


class Action(Base):
    __tablename__ = "actions"
    __table_args__ = (
        CheckConstraint("event IN ('scan_created','report_viewed')", name="valid_event"),
        Index("ix_actions_time", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    scan_id: Mapped[UUID] = mapped_column(ForeignKey("scans.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    event: Mapped[str]
    request_id: Mapped[UUID]
