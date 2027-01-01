"""Independent signals from sender identity, link targets, text and filenames."""

import re
from collections.abc import Iterator
from difflib import SequenceMatcher
from ipaddress import ip_address
from itertools import chain
from unicodedata import normalize
from urllib.parse import urlsplit

import tldextract

from .models import Link, ParsedEmail, Signal

# The CLI dependency pins the bundled suffix snapshot. Never fetch one during a scan.
SUFFIXES = tldextract.TLDExtract(
    suffix_list_urls=(), cache_dir=None, include_psl_private_domains=True,
    extra_suffixes=["example", "test", "invalid"],
)
PROTECTED = {
    "northbank": "northbank.example",
    "microsoft": "microsoft.com",
    "google": "google.com",
    "paypal": "paypal.com",
}
SHORTENERS = {"bit.ly", "tinyurl.com", "t.co", "short.example"}
MAX_HOST_LENGTH = 253
MIN_BRAND_SIMILARITY = 0.82
DEEP_HOST_DOTS = 4
LONG_LABEL_LENGTH = 12
MIN_LABEL_DIGITS = 4


def hostname(value: str) -> str:
    try:
        host = value.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        return ""
    if len(host) > MAX_HOST_LENGTH or not re.fullmatch(r"[a-z0-9.:_-]+", host):
        return ""
    return host


def site(host: str) -> str:
    """Compare registrable sites using the offline public suffix snapshot."""
    return SUFFIXES(host).top_domain_under_public_suffix or host


def mimicked_brand(host: str) -> tuple[str, str] | None:
    domain = site(host)
    label = domain.split(".")[0]
    subdomains = host.removesuffix(domain).rstrip(".").split(".")
    for brand, trusted in PROTECTED.items():
        if domain == trusted:
            continue
        if brand in subdomains:
            return "BRAND_SUBDOMAIN", f"{brand} is a subdomain of {domain}"
        # Similarity applies to the registrable label, never the full address.
        if abs(len(label) - len(brand)) > 1:
            continue
        if SequenceMatcher(None, label, brand).ratio() >= MIN_BRAND_SIMILARITY:
            return "LOOKALIKE", f"{domain} resembles {trusted}"
    return None


def sender_rules(mail: ParsedEmail) -> Iterator[Signal]:
    """Compare claimed identity and reply routing without authenticating the sender."""
    host = hostname(mail.sender)
    if not host:
        if mail.sender:
            mail.limitations.append("Invalid sender domain. Sender checks skipped.")
        return
    domain = site(host)
    mimic = mimicked_brand(host)
    if mimic:
        yield Signal(*mimic)
    name = normalize("NFKC", mail.display_name).casefold()
    for brand, trusted in PROTECTED.items():
        if domain == trusted:
            continue
        if re.search(rf"\b{re.escape(brand)}\b", name):
            yield Signal("DISPLAY_NAME", f"Claims {brand}, sent from {domain}")

    reply = hostname(mail.reply_to)
    if reply and site(reply) != domain:
        yield Signal("REPLY_TO", f"From {domain}, replies to {site(reply)}")


def domain_rules(host: str) -> Iterator[Signal]:
    """Score observable naming patterns without guessing domain reputation."""
    mimic = mimicked_brand(host)
    if mimic:
        yield Signal("LINK_IMPERSONATION", mimic[1])
    domain = site(host)
    if domain in SHORTENERS:
        yield Signal("SHORT_LINK", domain)

    # CDN subdomains often contain long identifiers. Inspect only the site label.
    label = domain.split(".")[0]
    if host.count(".") >= DEEP_HOST_DOTS:
        yield Signal("DOMAIN_STRUCTURE", f"Deep hostname under {domain}")
    elif any(part.startswith("xn--") for part in host.split(".")):
        yield Signal("DOMAIN_STRUCTURE", f"Encoded label in {domain}")
    elif (
        len(label) >= LONG_LABEL_LENGTH
        and sum(c.isdigit() for c in label) >= MIN_LABEL_DIGITS
        and any(c.isalpha() for c in label)
    ):
        yield Signal("DOMAIN_STRUCTURE", f"Long mixed letter/digit label in {domain}")


def link_rules(links: list[Link], mail: ParsedEmail) -> Iterator[Signal]:
    """Inspect HTTP destinations and labels without following the links."""
    for link in links:
        target = link.target
        if target.lower().startswith("www."):
            target = "//" + target
        try:
            parsed = urlsplit(target)
            if parsed.scheme not in ("http", "https", "") or not parsed.netloc:
                mail.limitations.append("A non-web or relative link was skipped.")
                continue
            host = hostname(parsed.hostname or "")
            if not host:
                raise ValueError
        except ValueError:
            mail.limitations.append("A malformed link was skipped.")
            continue

        if parsed.username is not None:
            yield Signal("LINK_USERINFO", f"Actual site after @ is {site(host)}")
        try:
            ip_address(host)
        except ValueError:
            yield from domain_rules(host)
        else:
            yield Signal("IP_LINK", host)

        label = link.label
        if label and "." in label and not any(c.isspace() for c in label):
            try:
                visible = urlsplit(label if "://" in label else "//" + label)
                claimed = hostname(visible.hostname or "")
            except ValueError:
                continue
            if "." in claimed and site(claimed) != site(host):
                yield Signal("LINK_MISMATCH", f"Shows {site(claimed)}, opens {site(host)}")


PHRASES = {
    "CREDENTIALS": re.compile(
        r"\b(?:verify|confirm|enter|submit|send|provide|share|update|reset)"
        r" (?:us |me )?(?:your |the )?"
        r"(?:password|credentials|login details|verification code|one-time code|otp)\b"
    ),
    "PAYMENT": re.compile(
        r"\b(?:wire (?:the )?(?:funds|money)|transfer (?:the )?(?:funds|money)|"
        r"buy gift cards|(?:change|update) (?:our |the )?bank details)\b"
    ),
    "THREAT": re.compile(
        r"\baccount (?:has been |will be |is |was )?(?:suspended|locked|disabled|closed)\b"
    ),
    "URGENCY": re.compile(
        r"\b(?:urgent(?:ly)?|immediately|act now|within 24 hours|final warning)\b"
    ),
}


NEGATIONS = ("never ", "do not ", "don't ", "will not ")


def wording_rules(text: str) -> Iterator[Signal]:
    for key, pattern in PHRASES.items():
        for match in pattern.finditer(text):
            # Common security advice should not count as a request.
            if not text.endswith(NEGATIONS, 0, match.start()):
                yield Signal(key, match.group())
                break


def content_rules(mail: ParsedEmail) -> Iterator[Signal]:
    """Check each part independently. Only signals in one body can earn context points."""
    if mail.subject:
        yield from wording_rules(mail.subject.text)
        yield from link_rules(mail.subject.links, mail)
    for part in mail.parts:
        matched = set()
        for signal in chain(wording_rules(part.text), link_rules(part.links, mail)):
            matched.add(signal.rule_id)
            yield signal
        if {"CREDENTIALS", "THREAT", "IP_LINK"} <= matched:
            yield Signal(
                "CREDENTIAL_PRESSURE", "Credential request, account threat and IP link in one body"
            )


EXECUTABLE = {"exe", "scr", "bat", "cmd", "js", "vbs", "ps1", "msi", "com", "hta", "lnk"}
MACROS = {"docm", "xlsm", "pptm", "xlam"}
ARCHIVES = {"zip", "rar", "7z", "gz", "tar"}
DECOYS = {"pdf", "txt", "doc", "docx", "xls", "xlsx", "jpg", "png"}


def attachment_rules(mail: ParsedEmail) -> Iterator[Signal]:
    """Compare the final suffix with a possible decoy without opening the attachment."""
    for name in mail.filenames:
        filename = normalize("NFKC", name).casefold().rstrip(". ")
        parts = filename.split(".")
        if len(parts) < 2:
            continue
        ext = parts[-1]
        if ext in EXECUTABLE:
            yield Signal("EXECUTABLE", f"File extension .{ext}")
        if ext in MACROS:
            yield Signal("MACROS", f"File extension .{ext}")
        if ext in ARCHIVES:
            yield Signal("ARCHIVE", f"File extension .{ext}")
        if len(parts) >= 3 and parts[-2] in DECOYS and ext in EXECUTABLE | MACROS | ARCHIVES:
            yield Signal("DOUBLE_EXTENSION", f"Filename ends in .{parts[-2]}.{ext}")
