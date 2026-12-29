from email.message import EmailMessage
from pathlib import Path

import pytest

from app.detection import ScanError, analyze
from app.detection.parser import MAX_BYTES, MAX_LINKS, MAX_TEXT


@pytest.mark.parametrize(("name", "expected"), [
    ("file.xlsm", {"MACROS"}),
    ("report.pdf.ZIP", {"DOUBLE_EXTENSION", "ARCHIVE"}),
    ("report.PDF", set()),
    ("photo.jpg.ps1", {"DOUBLE_EXTENSION", "EXECUTABLE"}),
    ("summary.v2.docx", set()),
    ("statement.docm", {"MACROS"}),
])
def test_attachment_metadata_only(name: str, expected: set[str]) -> None:
    msg = EmailMessage()
    msg.set_content("See attachment.")
    msg.add_attachment("Enter your password at http://192.0.2.10", filename=name)
    report = analyze(msg.as_bytes())
    assert {item.rule_id for item in report.findings} == expected
    assert "File contents" in " ".join(report.limitations)


def test_duplicate_alternative_bodies_only_score_once() -> None:
    msg = EmailMessage()
    msg.set_content("Confirm your password.", cte="base64")
    msg.add_alternative("<p>Confirm your <b>password</b>.</p>", subtype="html")
    report = analyze(msg.as_bytes())
    assert report.score == 20
    assert len(report.findings) == 1


@pytest.mark.parametrize("raw", [
    b"From: invalid-address\n\nEnter your password",
    b"From: one@example.org\nFrom: two@example.net\n\nEnter your password",
    b"From: broken@ \n\nEnter your password",
    b"From: unclosed <a@\n\nEnter your password",
])
def test_ambiguous_header_does_not_suppress_body(raw: bytes) -> None:
    report = analyze(raw)
    assert report.score == 20
    assert "From" in " ".join(report.limitations)


def test_body_only_reports_missing_checks(samples: Path) -> None:
    report = analyze((samples / "body-only.txt").read_bytes())
    assert "attachment checks unavailable" in " ".join(report.limitations)


def test_charset_fallback_and_malformed_url() -> None:
    report = analyze(b"Content-Type: text/plain; charset=bogus\n\nUrgent http://[broken")
    assert report.score == 5
    notes = " ".join(report.limitations)
    assert "charset" in notes and "malformed link" in notes


def test_utf8_with_headers_but_no_charset() -> None:
    report = analyze("From: desk@example.org\n\nＡＣＴ　ＮＯＷ".encode())
    assert report.score == 5
    assert "could not be decoded" not in " ".join(report.limitations)


def test_transfer_encoding_header_without_other_headers() -> None:
    assert analyze(b"Content-Transfer-Encoding: base64\n\nVXJnZW50").score == 5


@pytest.mark.parametrize("file", ["empty.txt", "malformed.txt"])
def test_invalid_fixtures(samples: Path, file: str) -> None:
    with pytest.raises(ScanError):
        analyze((samples / file).read_bytes())


@pytest.mark.parametrize(("raw", "message"), [
    (b" \t\r\n", "empty"),
    (b"\x00", "Binary"),
    (b"x" * (MAX_BYTES + 1), "2 MiB"),
    (b"x" * (MAX_TEXT + 1), "Decoded text"),
    (b"Subject: " + b"a" * 32768 + b"\n\nBody", "headers"),
    (b"https://example.org " * (MAX_LINKS + 1), "Too many links"),
    (b"http://example.org/" + b"b" * 2049, "2048"),
    (b"<script>Enter your password</script>", "No analyzable"),
])
def test_rejected_inputs(raw: bytes, message: str) -> None:
    with pytest.raises(ScanError, match=message):
        analyze(raw)


def test_mime_part_count_limit() -> None:
    raw = (b"Content-Type: multipart/mixed; boundary=xyz\n\n" +
           b"--xyz\nContent-Type: text/plain\n\nhello\n" * 50 + b"--xyz--\n")
    with pytest.raises(ScanError, match="MIME parts"):
        analyze(raw)


def test_depth_limit() -> None:
    msg = EmailMessage()
    current = msg
    for _ in range(9):
        current.make_mixed()
        child = EmailMessage()
        current.attach(child)
        current = child
    current.set_content("body")
    with pytest.raises(ScanError, match="nesting"):
        analyze(msg.as_bytes())


def test_attachment_count_limit() -> None:
    msg = EmailMessage()
    msg.set_content("body")
    for _ in range(21):
        msg.add_attachment("inert", filename="example.txt")
    with pytest.raises(ScanError, match="attachments"):
        analyze(msg.as_bytes())


@pytest.mark.parametrize("content", [
    b"Content-Type: application/octet-stream\n\nunreadable",
    b"Content-Transfer-Encoding: base64\n\n%%%",
    b"Content-Type: text/html\n\n<style>body{color:red}</style>",
])
def test_subject_cannot_mask_unreadable_body(content: bytes) -> None:
    with pytest.raises(ScanError, match="No analyzable"):
        analyze(b"Subject: Normal update\n" + content)


def test_link_limit_is_shared_across_alternatives() -> None:
    message = EmailMessage()
    message.set_content("https://example.org " * MAX_LINKS)
    message.add_alternative('<a href="https://example.org">Site</a>', subtype="html")
    with pytest.raises(ScanError, match="Too many links"):
        analyze(message.as_bytes())


def test_mime_filename_metadata_and_url_secrets_are_redacted() -> None:
    message = EmailMessage()
    message.set_content(
        '<a href="https://private:pass@token.example.net/path?code=secret">example.org</a>',
        subtype="html",
    )
    message.add_attachment("unseen", filename="sensitive-name.pdf.exe")
    output = repr(analyze(message.as_bytes()))
    assert "example[.]net" in output
    for fragment in ("private", "pass@", "token", "secret", "sensitive-name", "unseen"):
        assert fragment not in output
