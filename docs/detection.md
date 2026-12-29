# How PhishTrace makes a decision

## Pipeline

1. The CLI reads at most 2 MiB plus one byte. The engine repeats the size check for direct callers.
2. [The parser](../backend/app/detection/parser.py) accepts a body-only message or recognizes email headers in the first block. It extracts the subject, sender and reply domains, visible text, web links and attachment names. The parser decodes body transfer encodings, honors declared character sets and defaults to UTF-8.
3. HTML is tokenized in memory. Anchor labels are kept with their destinations. Script and style content is ignored. Attachment payloads are never executed, extracted to disk or inspected for malware.
4. [Rules](../backend/app/detection/rules.py) emit a rule identifier and an evidence example. Wording is normalized with Unicode NFKC, case folding and whitespace folding. Link and sender checks use IDNA domain labels and a bundled public suffix snapshot that includes private suffixes.
5. [The scorer](../backend/app/detection/scoring.py) keeps the first example of each rule, applies direct signals by descending weight and then rule ID, and awards only the remaining points in that category. A single context rule runs last. The final score is the sum of the awarded points. A zero-point finding still explains relevant evidence.
6. [The report](../backend/app/detection/models.py) includes the classification, summary, findings, limitations and engine version. It omits the original message. URLs are reduced to host evidence and dots are displayed as `[.]`. Evidence is limited to 200 characters.

## Scoring policy 1.1

The weights are engineering choices for triage. They have not been calibrated against a labeled production dataset. A score of 75 does not imply a 75% phishing probability.

| Score | Classification | Interpretation |
|---|---|---|
| 0–19 | Low | Few observed signals. Check coverage before relying on this result. |
| 20–49 | Medium | Review suspicious evidence manually. |
| 50–74 | High | Likely phishing. Verify through another trusted channel. |
| 75–100 | Critical | Several strong signals. Avoid interacting with the message. |

| Category and cap | Rule | Base points | Trigger |
|---|---|---:|---|
| Sender · 30 | LOOKALIKE | 30 | Similar protected brand label under a different registrable domain |
| | BRAND_SUBDOMAIN | 20 | Exact protected brand in an unrelated subdomain |
| | DISPLAY_NAME | 20 | Protected name in a display name from another site |
| | REPLY_TO | 10 | From and Reply-To have different registrable domains |
| Links · 25 | LINK_MISMATCH | 25 | URL-like HTML label and destination point to different sites |
| | LINK_IMPERSONATION | 20 | Link destination resembles a protected brand or uses it in a subdomain |
| | LINK_USERINFO | 20 | URL embeds a user information component before the host |
| | IP_LINK | 20 | IPv4 or IPv6 literal as the host |
| | SHORT_LINK | 5 | Host belongs to the configured shortener set |
| | DOMAIN_STRUCTURE | 5 | Deep hostname, encoded label or a long mixed letter/digit site label |
| Wording · 20 | CREDENTIALS | 20 | Request for passwords, login details, credentials or codes |
| | PAYMENT | 15 | Money transfer, gift card or bank detail change request |
| | THREAT | 10 | Account suspension, lock, closure or disablement |
| | URGENCY | 5 | Explicit time pressure |
| Attachments · 25 | EXECUTABLE | 25 | Executable or script filename extension |
| | DOUBLE_EXTENSION | 20 | Document or image extension followed by a risky extension |
| | MACROS | 15 | Macro-capable office document extension |
| | ARCHIVE | 5 | Archive extension |
| Context · 10 | CREDENTIAL_PRESSURE | 10 | Credential request, account threat and IP link in one body part |

Sender names and filename extensions are easy to manipulate. A single suspicious category can prompt review, but high risk requires evidence across categories. An urgent meeting reminder alone scores 5. A numeric destination merits review at 20 because it obscures site identity, though internal systems also use IP addresses. An executable named like a PDF scores 25, including zero additional points for the disguise once the executable fills the attachment cap.

### Why combine these three signals?

Legitimate router setup instructions can request a password and point to an IP address. That pair alone stays at 40. A threat of losing account access introduces pressure, but the credential request already consumes the entire wording allowance. The three signals together add up to 10 context points, once per message. Direct evidence takes priority. A base score of 95 leaves only 5 context points.

The three signals must occur in the same body part. The subject and different MIME alternatives cannot supply missing pieces. The match indicates co-occurrence. The scanner cannot tell whether an unrelated link elsewhere in that part is actually a login destination. Urgency alone never activates this rule. A warning that quotes a threat can still earn the 10 ordinary threat points.

### What counts as an unusual domain?

The structural rule awards 5 points at most once for any of these properties.

- A non-IP hostname contains at least four dots.
- A label starts with the internationalized domain encoding prefix `xn--`.
- The registrable site's first label contains at least 12 characters, including at least four digits and one letter. This check ignores identifiers in ordinary subdomains.

These are weak, configurable naming clues. Legitimate internationalized sites, dated event names and deep enterprise hostnames can match them. An unfamiliar but ordinary-looking domain can score zero. The suffix list separates sites from subdomains. It carries no popularity, age, ownership or reputation data. Known shorteners and possible brand impersonation have separate rules.

## Adjusting the policy

Edit `RULES`, `CAPS` and `BANDS` in the scoring module. Keep caps totaling 100, thresholds descending to zero and weights non-negative. Configure `PROTECTED`, `SHORTENERS`, `PHRASES` and extension sets in the rules module. The similarity check uses Python's SequenceMatcher ratio of at least 0.82 and a maximum length difference of one character. It compares the registrable label, excluding its public suffix. The synthetic Northbank entry supports repeatable demonstrations.

When changing the policy, review boundary and example tests, rerun the suite and update the report version. Changing a rule weight does not require editing the parser or the CLI.

## Resource and coverage limits

| Limit | Value |
|---|---:|
| Input | 2 MiB |
| Initial header block | 32 KiB |
| Decoded body and subject combined, including HTML markup | 256,000 characters |
| MIME parts including the root | 50 |
| Traversed MIME nesting, root at zero | 8 |
| Attachment metadata entries | 20 |
| Link occurrences before deduplication | 100 |
| Link target length | 2,048 characters |

Limit violations fail the scan. Empty, NUL-containing and structurally unreadable multipart input also fail. A subject alone cannot produce an assessment when there is no analyzable body, link or attachment name. Recoverable malformed addresses, missing headers, unknown encodings and skipped content produce limitations where detected. MIME depth is checked during traversal after parsing. These checks reduce work but do not provide a hard CPU or memory sandbox.

## What can go wrong

- A real sender can use a separate response service, an approved regional brand domain or a tracked link. These can trigger warnings.
- A legitimate password reset or payment instruction can resemble phishing. The wording check recognizes only a few immediate negations and cannot infer intent or reliably exclude quoted conversation.
- The protected brand list is small. Similarity can miss unfamiliar brands and visually similar Unicode characters. The suffix snapshot can age.
- Analysis covers explicit HTTP(S) and www links in text, plus web destinations in HTML anchors. It does not resolve redirects, fetch reputation, interpret CSS or replicate a browser. Other encodings and obfuscation may hide indicators.
- Header values are claims. The engine cannot authenticate the sender or verify mail server results. Filename checks reveal neither attachment contents nor malware.
- One rule contributes once per message. Multiple different indicators can still be related, including the same domain appearing in both a sender and a link. Category caps reduce that effect without modeling statistical independence.
- Even redacted evidence can reveal sensitive hostnames. Treat terminal output and saved transcripts as potentially private.
