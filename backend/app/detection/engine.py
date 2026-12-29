from itertools import chain

from .models import Report
from .parser import parse_email
from .rules import attachment_rules, content_rules, sender_rules
from .scoring import classify, score_signals


def analyze(raw: bytes) -> Report:
    """Analyze a message without network access, persistence or application state."""
    mail = parse_email(raw)
    signals = chain(sender_rules(mail), content_rules(mail), attachment_rules(mail))
    score, findings = score_signals(signals)
    level, summary = classify(score)
    return Report(score, level, summary, findings, tuple(dict.fromkeys(mail.limitations)))
