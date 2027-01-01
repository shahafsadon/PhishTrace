"""Bounded input parsing. Keep untrusted content in memory only."""

import re
from collections.abc import Iterator
from email import policy
from email.errors import MessageError
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import Policy
from html.parser import HTMLParser
from unicodedata import normalize

from .models import Link, ParsedEmail, ScanError, TextPart

MAX_BYTES = 2 * 1024 * 1024
MAX_HEADER_BYTES = 32 * 1024
MAX_URL_LENGTH = 2048
MAX_PARTS = 50
MAX_DEPTH = 8
MAX_ATTACHMENTS = 20
MAX_LINKS = 100
MAX_TEXT = 256_000

HEADER = re.compile(
    rb"(?im)^(?:from|to|subject|reply-to|date|mime-version|content-type|content-transfer-encoding):"
)
URL = re.compile(r"""(?i)\b(?:https?://|www\.)[^\s<>"']+""")
HTML = re.compile(r"(?i)<(?:html|body|div|p|a|script|style|img)\b")


def add_link(part: TextPart, target: str, label: str = "") -> None:
    if len(part.links) >= MAX_LINKS:
        raise ScanError(f"Too many links (maximum {MAX_LINKS}).")
    if len(target) > MAX_URL_LENGTH:
        raise ScanError(f"Link exceeds {MAX_URL_LENGTH} characters.")
    part.links.append(Link(target, label))


class TextExtractor(HTMLParser):
    """Collect text and anchor pairs without a browser or network access."""

    def __init__(self, part: TextPart):
        super().__init__()
        self.part = part
        self.chunks: list[str] = []
        self.hidden = False
        self.href = ""
        self.label: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("style", "script"):
            self.hidden = True
        if tag == "a":
            self.close_anchor()
            self.href = (dict(attrs).get("href") or "").strip()

    def handle_data(self, data: str) -> None:
        if self.hidden:
            return
        if self.href:
            self.label.append(data)
            self.chunks.append(URL.sub(" ", data))
        else:
            self.chunks.append(extract_links(self.part, data))

    def close_anchor(self) -> None:
        if self.href:
            add_link(self.part, self.href, "".join(self.label).strip())
        self.href = ""
        self.label.clear()

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self.close_anchor()
        if tag in ("style", "script"):
            self.hidden = False


def extract_links(part: TextPart, text: str) -> str:
    """Separate destinations from prose so URL paths cannot trigger wording rules."""

    def record(match: re.Match[str]) -> str:
        target = match.group().rstrip(".,;:!?)}")
        # A bare IPv6 URL needs its closing bracket, unlike a link wrapped in prose.
        if target.endswith("]") and target.count("]") > target.count("["):
            target = target[:-1]
        add_link(part, target)
        return " "

    return URL.sub(record, text)


def parse_mime(raw: bytes) -> EmailMessage:
    """Limit object creation while the standard library builds the MIME tree."""
    count = 0

    def new_part(*, policy: Policy) -> EmailMessage:
        nonlocal count
        count += 1
        if count > MAX_PARTS:
            raise ScanError(f"Too many MIME parts (maximum {MAX_PARTS}).")
        return EmailMessage(policy=policy)

    return BytesParser(_class=new_part, policy=policy.default).parsebytes(raw)


def read_address(message: EmailMessage, name: str, mail: ParsedEmail) -> tuple[str, str]:
    """Return domain and display name only for a single unambiguous address."""
    try:
        values = message.get_all(name, [])
    except (MessageError, ValueError, IndexError, AttributeError):
        mail.limitations.append(f"Malformed {name} header. Check skipped.")
        return "", ""
    if not values:
        if name == "From":
            mail.limitations.append("No From header. Sender checks unavailable.")
        return "", ""
    header = values[0]
    if len(values) != 1 or header.defects or len(header.addresses) != 1:
        mail.limitations.append(f"Malformed or ambiguous {name} header. Check skipped.")
        return "", ""
    entry = header.addresses[0]
    if not entry.domain or not entry.username:
        mail.limitations.append(f"Incomplete {name} address. Check skipped.")
        return "", ""
    return entry.domain, entry.display_name


def body_parts(part: EmailMessage, mail: ParsedEmail, depth: int = 0) -> Iterator[tuple[str, bool]]:
    """Yield decoded body text and its HTML flag. Skip attachment payloads."""
    if depth > MAX_DEPTH:
        raise ScanError(f"MIME nesting exceeds {MAX_DEPTH} levels.")
    if part.defects:
        mail.limitations.append("Malformed MIME structure. Some content may be missing.")

    filename = part.get_filename()
    if filename or part.get_content_disposition() == "attachment":
        if len(mail.filenames) >= MAX_ATTACHMENTS:
            raise ScanError(f"Too many attachments (maximum {MAX_ATTACHMENTS}).")
        mail.filenames.append(filename or "")
        if not filename:
            mail.limitations.append("An attachment has no filename.")
        return

    if part.get_content_maintype() == "multipart":
        if not part.is_multipart():
            raise ScanError("Malformed multipart email. Cannot safely identify the body.")
        for child in part.iter_parts():
            yield from body_parts(child, mail, depth + 1)
        return

    if part.get_content_type() not in ("text/plain", "text/html"):
        mail.limitations.append("Unsupported MIME content was skipped.")
        return

    payload = part.get_payload(decode=True) or b""
    try:
        text = payload.decode(part.get_content_charset() or "utf-8", "replace")
    except LookupError:
        text = payload.decode("utf-8", "replace")
        mail.limitations.append("Unknown charset. Used UTF-8 fallback.")
    if part.defects:
        mail.limitations.append("Malformed text encoding. Review the original message.")
    yield text, part.get_content_type() == "text/html"


def parse_text(text: str, html: bool, mail: ParsedEmail) -> TextPart:
    if "\ufffd" in text:
        mail.limitations.append("Some characters could not be decoded.")
    part = TextPart()
    if html:
        extractor = TextExtractor(part)
        extractor.feed(text)
        extractor.close()
        extractor.close_anchor()
        text = " ".join(extractor.chunks)
    else:
        text = extract_links(part, text)
    # Fold compatibility characters and spacing only after preserving link targets.
    part.text = " ".join(normalize("NFKC", text).casefold().split())
    return part


def read_message(raw: bytes, mail: ParsedEmail) -> None:
    first_block = raw.partition(b"\n\n")[0]
    subject = ""
    if HEADER.search(first_block) and re.match(rb"[\w-]+:", raw):
        if len(first_block) > MAX_HEADER_BYTES:
            raise ScanError("Email headers exceed 32 KiB.")
        message = parse_mime(raw)
        mail.sender, mail.display_name = read_address(message, "From", mail)
        mail.reply_to, _ = read_address(message, "Reply-To", mail)
        subject = str(message.get("Subject", ""))
        if not message.get("MIME-Version") and not message.get("Content-Type"):
            mail.limitations.append("No MIME metadata. Attachments cannot be assessed.")
        bodies = body_parts(message, mail)
    else:
        mail.limitations.append("No email headers. Sender and attachment checks unavailable.")
        bodies = iter([(raw.decode("utf-8", "replace"), False)])

    # Joining the subject to a body can invent a request or extend a negation.
    if subject:
        mail.subject = parse_text(subject, False, mail)
    total_chars = len(subject)
    total_links = len(mail.subject.links) if mail.subject else 0
    for text, html in bodies:
        total_chars += len(text)
        if total_chars > MAX_TEXT:
            raise ScanError(f"Decoded text exceeds {MAX_TEXT} characters.")
        part = parse_text(text, html or bool(HTML.search(text)), mail)
        total_links += len(part.links)
        if total_links > MAX_LINKS:
            raise ScanError(f"Too many links (maximum {MAX_LINKS}).")
        if part.text or part.links:
            mail.parts.append(part)

    if not mail.parts and not any(mail.filenames):
        raise ScanError("No analyzable email content. Check the body and encoding.")
    if mail.filenames:
        mail.limitations.append("Attachment names only. File contents were not inspected.")


def parse_email(raw: bytes) -> ParsedEmail:
    """Validate bytes and extract bounded evidence from text or MIME input."""
    if len(raw) > MAX_BYTES:
        raise ScanError("Input exceeds the 2 MiB limit.")
    if not raw.strip():
        raise ScanError("Email is empty.")
    if b"\x00" in raw:
        raise ScanError("Binary or NUL-containing input is unsupported.")

    raw = raw.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    mail = ParsedEmail()
    try:
        read_message(raw, mail)
    except ScanError:
        raise
    except (
        MessageError, ValueError, TypeError, IndexError, KeyError, AttributeError,
        RecursionError, AssertionError, OverflowError,
    ) as exc:
        # Library errors can contain message fragments. Never expose them in the CLI.
        raise ScanError("Malformed email. Unable to parse it safely.") from exc
    return mail
