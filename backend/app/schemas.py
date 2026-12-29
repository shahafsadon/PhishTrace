"""Public API contracts for queries, reports and audit history."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Risk = Literal["Low", "Medium", "High", "Critical"]


class Pagination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: int = Field(default=1, ge=1, le=1_000_000)
    page_size: int = Field(default=20, ge=1, le=100)


class ScanQuery(Pagination):
    classification: Risk | None = None


class ScanSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_at: datetime
    score: int
    classification: Risk
    engine_version: str
    duration_ms: int


class StoredFinding(BaseModel):
    """Only these engine fields can enter the findings JSON column."""

    model_config = ConfigDict(from_attributes=True)

    rule_id: str
    category: str
    title: str
    explanation: str
    points: int


class Finding(StoredFinding):
    evidence: str | None = Field(default=None, description="Safe POST preview only. Null in history.")


class ScanReport(ScanSummary):
    summary: str
    findings: list[Finding]
    limitations: list[str]


class ActionRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    scan_id: UUID
    created_at: datetime
    event: Literal["scan_created", "report_viewed"]
    request_id: UUID


class Page[T](BaseModel):
    page: int
    page_size: int
    total: int
    items: list[T]


class ErrorResponse(BaseModel):
    code: str
    message: str
    request_id: UUID
