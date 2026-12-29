from dataclasses import dataclass, field


ENGINE_VERSION = "1.1"


class ScanError(ValueError):
    """An input error safe to display without exposing the original message."""


@dataclass(frozen=True)
class Link:
    target: str
    label: str = ""


@dataclass
class TextPart:
    """Keep the subject and each MIME alternative separate for context checks."""

    text: str = ""
    links: list[Link] = field(default_factory=list)


@dataclass
class ParsedEmail:
    sender: str = ""
    display_name: str = ""
    reply_to: str = ""
    subject: TextPart | None = None
    parts: list[TextPart] = field(default_factory=list)
    filenames: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Signal:
    rule_id: str
    evidence: str


@dataclass(frozen=True)
class Finding:
    rule_id: str
    category: str
    title: str
    evidence: str
    explanation: str
    points: int


@dataclass(frozen=True)
class Report:
    """Explainable assessment without the original message or attachment data."""

    score: int
    classification: str
    summary: str
    findings: tuple[Finding, ...]
    limitations: tuple[str, ...]
    engine_version: str = ENGINE_VERSION
