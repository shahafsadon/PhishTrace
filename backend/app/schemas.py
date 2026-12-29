"""Public API contracts for queries, reports and audit history."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

Risk = Literal["Low", "Medium", "High", "Critical"]


class ScanStats(BaseModel):
    total: int
    counts: dict[Risk, int]
    average_duration_ms: float | None
    engine_version: str


class Pagination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: int = Field(default=1, ge=1, le=1_000_000)
    page_size: int = Field(default=20, ge=1, le=100)


class ScanQuery(Pagination):
    classification: Risk | None = None
    scan_id: str | None = Field(default=None, min_length=1, max_length=36)

    @field_validator("scan_id")
    @classmethod
    def normalize_prefix(cls, value: str) -> str:
        """Accept hexadecimal digits or a prefix of the canonical UUID spelling."""
        prefix = value.lower()
        digits = prefix.replace("-", "")
        if not 1 <= len(digits) <= 32 or any(c not in "0123456789abcdef" for c in digits):
            raise ValueError("Invalid scan ID")
        if "-" in prefix and not str(UUID(hex=digits.ljust(32, "0"))).startswith(prefix):
            raise ValueError("Invalid scan ID separators")
        return digits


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
    scoring_note: str | None = None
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
