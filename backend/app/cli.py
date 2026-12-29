"""Run with python -m app.cli FILE from the backend directory."""

import argparse
import sys
from pathlib import Path

from .detection import Report, ScanError, analyze
from .detection.parser import MAX_BYTES


def format_report(report: Report) -> str:
    """Render only the approved report fields, never the original email."""
    lines = [
        f"Risk score: {report.score}/100 (heuristic, not a probability)",
        f"Classification: {report.classification}",
        f"Summary: {report.summary}",
        "",
        "Indicators:",
    ]
    if not report.findings:
        lines.append("  None detected.")
    for item in report.findings:
        lines.extend([
            f"  [{item.category}] {item.title} (+{item.points})",
            f"    Evidence: {item.evidence}",
            f"    {item.explanation}",
        ])
    lines.extend([
        "",
        "Limitations:",
        "  Offline checks only. Sender authenticity and live destinations are unverified.",
    ])
    lines.extend(f"  {note}" for note in report.limitations)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Return zero for any completed scan and two for invalid input."""
    parser = argparse.ArgumentParser(description="Analyze a .txt or .eml email offline.")
    parser.add_argument("file", type=Path)
    args = parser.parse_args(argv)
    if args.file.suffix.lower() not in {".txt", ".eml"}:
        parser.error("Expected a .txt or .eml file.")
    try:
        with args.file.open("rb") as stream:
            report = analyze(stream.read(MAX_BYTES + 1))
    except OSError:
        print("Error: Cannot read email file. Check the path and permissions.", file=sys.stderr)
        return 2
    except ScanError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(format_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
