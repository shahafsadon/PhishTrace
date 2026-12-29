import socket
from email.message import EmailMessage
from pathlib import Path

import pytest

from app.detection import analyze
from app.detection.models import Signal
from app.detection.scoring import CAPS, RULES, classify, score_signals


@pytest.mark.parametrize(("file", "score", "expected"), [
    ("business.txt", 0, set()),
    ("urgent.txt", 5, {"URGENCY"}),
    ("credentials.txt", 60,
     {"IP_LINK", "CREDENTIALS", "REPLY_TO", "THREAT", "URGENCY", "CREDENTIAL_PRESSURE"}),
    ("lookalike.txt", 30, {"LOOKALIKE", "DISPLAY_NAME"}),
    ("ip-link.txt", 20, {"IP_LINK"}),
    ("misleading.eml", 25, {"LINK_MISMATCH"}),
    ("attachment.eml", 25, {"DOUBLE_EXTENSION", "EXECUTABLE"}),
    ("body-only.txt", 0, set()),
])
def test_synthetic_examples(samples: Path, file: str, score: int, expected: set[str]) -> None:
    report = analyze((samples / file).read_bytes())
    assert report.score == score
    assert {item.rule_id for item in report.findings} == expected
    assert all(item.explanation and item.evidence for item in report.findings)


@pytest.mark.parametrize(("score", "band"), [
    (0, "Low"), (19, "Low"), (20, "Medium"), (49, "Medium"),
    (50, "High"), (74, "High"), (75, "Critical"), (100, "Critical"),
])
def test_boundaries(score: int, band: str) -> None:
    assert classify(score)[0] == band


def test_combined_is_deterministic_and_explainable(samples: Path) -> None:
    raw = (samples / "combined.eml").read_bytes()
    result = analyze(raw)
    assert result == analyze(raw) == analyze(raw.replace(b"\r\n", b"\n"))
    assert result.score == sum(f.points for f in result.findings) == 100
    assert result.classification == "Critical"
    assert {f.rule_id for f in result.findings if f.points} == {
        "LOOKALIKE", "LINK_MISMATCH", "CREDENTIALS", "EXECUTABLE",
    }
    for category, limit in CAPS.items():
        assert sum(f.points for f in result.findings if f.category == category) == limit


def test_one_rule_one_vote_even_across_multiple_urls() -> None:
    link = b"urgent https://192.0.2.10/ "
    report = analyze(link * 10 + b"http://192.0.2.11")
    assert report.score == 25
    assert len(report.findings) == 2


def test_caps_prioritize_strongest_regardless_of_match_order() -> None:
    candidates = [Signal(key, "sample") for key in RULES]
    assert score_signals(candidates) == score_signals(reversed(candidates))
    assert score_signals(candidates)[0] == 100
    result = analyze(b"Your account is locked. Please wire the funds.")
    assert [(f.rule_id, f.points) for f in result.findings] == [("PAYMENT", 15), ("THREAT", 5)]


@pytest.mark.parametrize(("content", "rule"), [
    ("From: Northbank <team@example.org>\n\nMonthly summary", "DISPLAY_NAME"),
    ("From: agent@northb4nk.example\n\nMonthly summary", "LOOKALIKE"),
    ("From: agent@northbank.example.net\n\nMonthly summary", "BRAND_SUBDOMAIN"),
    ("http://northbank.example.net", "LINK_IMPERSONATION"),
    ("http://northb4nk.example", "LINK_IMPERSONATION"),
    ("https://northbank.example@billing.example.org", "LINK_USERINFO"),
    ("https://[2001:db8::4]/", "IP_LINK"),
    ("https://short.example/r", "SHORT_LINK"),
    ("https://mail.login.docs.example.org/", "DOMAIN_STRUCTURE"),
    ("<a href='https://example.net'><b>example.org</b></a>", "LINK_MISMATCH"),
    ("<a href='//example.net'>https://example.org/</a>", "LINK_MISMATCH"),
    ("Please provide your verification code.", "CREDENTIALS"),
    ("Please update our bank details.", "PAYMENT"),
    ("Your account has been disabled.", "THREAT"),
    ("ＡＣＴ　ＮＯＷ", "URGENCY"),
])
def test_individual_signals(content: str, rule: str) -> None:
    assert rule in {f.rule_id for f in analyze(content.encode()).findings}


@pytest.mark.parametrize("content", [
    "From: Northbank <support@portal.northbank.example>\n\nQuarterly review",
    "From: desk@news.example.co.uk\nReply-To: staff@other.example.co.uk\n\nFYI",
    "We will never ask for a password. Never share your verification code.",
    "Do not send your password to anyone.",
    "<a href='https://help.example.org'>https://example.org</a>",
    "https://example.org/192.0.2.20",
    "https://portal.northbank.example",
    "https://example.org/report?contact=someone@example.net",
    "A report on urgency and password hygiene.",
])
def test_benign_cases(content: str) -> None:
    assert analyze(content.encode()).score == 0


def test_no_network_script_processing_or_private_link_details(
    monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_network(*args: object, **kwargs: object) -> None:
        pytest.fail("network access during analysis")

    monkeypatch.setattr(socket, "getaddrinfo", unexpected_network)
    monkeypatch.setattr(socket.socket, "connect", unexpected_network)
    result = analyze(
        b'<script>confirm your password</script><img src="https://192.0.2.12">'
        b'<a href="https://example.net/private?ticket=secret">example.org</a>'
    )
    assert result.score == 25
    assert "secret" not in repr(result)
    assert "private" not in repr(result)
    assert "example[.]net" in result.findings[0].evidence


@pytest.mark.parametrize(("email", "score", "band", "rules"), [
    ("""Subject: Urgent meeting

We have an urgent meeting today.
Please review the quarterly report immediately
and join the meeting at 14:00.""", 5, "Low", {"URGENCY"}),
    ("""Subject: Account verification required

Dear customer,

Your account will be suspended.
Please confirm your password immediately
to prevent permanent account closure.

Visit http://192.0.2.45/verify

Security Department""", 50, "High",
     {"CREDENTIALS", "IP_LINK", "THREAT", "URGENCY", "CREDENTIAL_PRESSURE"}),
    ("""Subject: Security awareness training

Never enter your password on suspicious websites.
Never confirm your password through email.
Attackers may falsely claim that your account
will be suspended.

Please report suspicious emails to our security team.""", 10, "Low", {"THREAT"}),
], ids=["urgent-meeting", "pressured-login", "security-training"])
def test_manual_examples(email: str, score: int, band: str, rules: set[str]) -> None:
    report = analyze(email.encode())
    assert (report.score, report.classification) == (score, band)
    assert {finding.rule_id for finding in report.findings} == rules
    assert sum(finding.points for finding in report.findings) == score


@pytest.mark.parametrize(("email", "score"), [
    ("Enter your password to manage the router at https://192.0.2.1/admin", 40),
    ("Account locked. Never share your password. Read http://192.0.2.2/help", 30),
    ("Account locked. Reset your password at https://help.example.org", 20),
    ("Subject: Account locked\n\nEnter your password at https://192.0.2.2", 40),
    ("Read https://example.org/urgent?account=locked", 0),
    ("Read https://a1b2c3d4e5f6.example.org", 0),
    ("Read https://obscure.example", 0),
])
def test_benign_context_does_not_escalate(email: str, score: int) -> None:
    report = analyze(email.encode())
    assert report.score == score
    assert all(item.category != "Context" for item in report.findings)


def test_subject_negation_does_not_suppress_body_request() -> None:
    report = analyze(b"Subject: Never\n\nEnter your password")
    assert [finding.rule_id for finding in report.findings] == ["CREDENTIALS"]
    assert report.score == 20


def test_credential_phrase_cannot_span_subject_and_body() -> None:
    report = analyze(b"Subject: Confirm\n\nYour password was changed.")
    assert not report.findings
    assert report.score == 0


def test_context_does_not_cross_mime_alternatives() -> None:
    message = EmailMessage()
    message.set_content("Your account is locked. Enter your password.")
    message.add_alternative("<p>Lab guide at https://192.0.2.1</p>", subtype="html")
    assert analyze(message.as_bytes()).score == 40


def test_context_is_awarded_once_and_never_exceeds_100() -> None:
    text = b"Account disabled. Send your verification code. https://[2001:db8::1] "
    report = analyze(text * 3)
    assert report.score == 50
    assert [item.points for item in report.findings if item.category == "Context"] == [10]
    # 30 sender + 20 link + 20 credential request + 25 attachment leaves 5.
    message = EmailMessage()
    message["From"] = "team@northb4nk.example"
    message.set_content(text.decode())
    message.add_attachment("placeholder", filename="demo.exe")
    capped = analyze(message.as_bytes())
    assert capped.score == sum(item.points for item in capped.findings) == 100
    assert capped.findings[-1].points == 5


@pytest.mark.parametrize("url", [
    "https://a1b2c3d4e5f6.example",
    "https://docs.dept.portal.example.org",
    "https://bücher.example",
])
def test_structural_domain_signals_are_weak(url: str) -> None:
    result = analyze(url.encode())
    assert result.score == 5
    assert result.findings[0].rule_id == "DOMAIN_STRUCTURE"
