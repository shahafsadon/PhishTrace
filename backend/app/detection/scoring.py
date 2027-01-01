"""The scoring policy. Change weights here, independently of matching logic."""

from collections.abc import Iterable
from dataclasses import dataclass
from unicodedata import category

from .models import Finding, Signal


@dataclass(frozen=True)
class Rule:
    category: str
    weight: int
    title: str
    explanation: str


# Related clues can describe the same tactic. Cap each category so a pile of
# similar findings cannot dominate the assessment.
CAPS = {"Sender": 30, "Links": 25, "Wording": 20, "Attachments": 25}
MAX_SCORE = 100
MAX_EVIDENCE_LENGTH = 200
BANDS = (
    (75, "Critical", "Strong evidence of phishing. Avoid interacting with the message."),
    (50, "High", "Likely phishing. Verify the request through a trusted channel."),
    (20, "Medium", "Suspicious message. Review the evidence before acting."),
    (0, "Low", "Few or no phishing indicators found. This does not confirm safety."),
)

RULES = {
    "LOOKALIKE": Rule("Sender", 30, "Lookalike sender domain",
                      "A small spelling change can imitate a trusted domain."),
    "BRAND_SUBDOMAIN": Rule("Sender", 20, "Brand in an unrelated subdomain",
                            "A protected name appears to the left of another site's domain."),
    "DISPLAY_NAME": Rule("Sender", 20, "Possible display name impersonation",
                         "The claimed organization and the sender domain differ."),
    "REPLY_TO": Rule("Sender", 10, "Different reply domain",
                     "Replies go to another domain. Mailing services can also do this."),
    "LINK_MISMATCH": Rule("Links", 25, "Misleading link label",
                          "The visible destination and actual link lead to different sites."),
    "LINK_IMPERSONATION": Rule("Links", 20, "Possible brand impersonation in a link",
                               "The destination resembles a protected brand on a different site."),
    "LINK_USERINFO": Rule("Links", 20, "User information in a link",
                          "Text before the @ sign can disguise the actual destination."),
    "IP_LINK": Rule("Links", 20, "IP address link",
                    "A numeric address makes the destination harder to recognize."),
    "SHORT_LINK": Rule("Links", 5, "Shortened link",
                       "The final destination is hidden and was not followed."),
    "DOMAIN_STRUCTURE": Rule("Links", 5, "Unusual domain structure",
                             "Unusual naming can obscure a site. Legitimate sites use it too."),
    "CREDENTIALS": Rule("Wording", 20, "Credential request",
                        "The message asks for a password, login details or verification code."),
    "PAYMENT": Rule("Wording", 15, "Financial request",
                    "Confirm money transfers or changed payment details independently."),
    "THREAT": Rule("Wording", 10, "Account threat",
                   "Threats of lost access can pressure recipients into acting."),
    "URGENCY": Rule("Wording", 5, "Urgent wording",
                    "Time pressure is weak evidence and is common in legitimate mail."),
    "EXECUTABLE": Rule("Attachments", 25, "Executable or script attachment",
                       "Opening this file type can run code."),
    "DOUBLE_EXTENSION": Rule("Attachments", 20, "Disguised filename",
                             "An extra extension may hide the actual file type."),
    "MACROS": Rule("Attachments", 15, "Macro-enabled document",
                   "This format supports embedded macros."),
    "ARCHIVE": Rule("Attachments", 5, "Archive attachment",
                    "The contents of the archive were not inspected."),
    "CREDENTIAL_PRESSURE": Rule("Context", 10, "Account pressure alongside a numeric link",
                                "The threat adds pressure to a request for credentials in a "
                                "message with a numeric destination."),
}


def classify(score: int) -> tuple[str, str]:
    """Return the risk band and an action-oriented summary."""
    for minimum, level, summary in BANDS:
        if score >= minimum:
            return level, summary
    raise ValueError("Scores must be non-negative.")


def safe_evidence(value: str) -> str:
    # No terminal escapes, invisible direction overrides or clickable domains.
    text = "".join(c if not category(c).startswith("C") else " " for c in value)
    return " ".join(text.split()).replace(".", "[.]")[:MAX_EVIDENCE_LENGTH]


def score_signals(signals: Iterable[Signal]) -> tuple[int, tuple[Finding, ...]]:
    """Score each rule once, with category caps applied before any context points."""
    # One representative example per rule. Strongest rules spend the budget first.
    first: dict[str, str] = {}
    for signal in signals:
        first.setdefault(signal.rule_id, signal.evidence)

    def priority(rule_id: str) -> tuple[bool, int, str]:
        rule = RULES[rule_id]
        return rule.category == "Context", -rule.weight, rule_id

    remaining = CAPS.copy()
    findings = []
    score = 0
    for rule_id in sorted(first, key=priority):
        rule = RULES[rule_id]
        if rule.category == "Context":
            # The interaction can never displace direct evidence or exceed 100.
            points = min(rule.weight, MAX_SCORE - score)
        else:
            points = min(rule.weight, remaining[rule.category])
            remaining[rule.category] -= points
        score += points
        findings.append(Finding(
            rule_id, rule.category, rule.title, safe_evidence(first[rule_id]),
            rule.explanation, points,
        ))
    return score, tuple(findings)
