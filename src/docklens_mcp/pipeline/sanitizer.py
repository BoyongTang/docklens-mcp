"""Clean individual physical lines before parsing, clustering or slicing."""

from __future__ import annotations

import json
import re

from docklens_mcp.pipeline.parser import LogRecord, split_timestamp_ns
from docklens_mcp.schemas import EnvEntry

_SENSITIVE_RE = re.compile(
    r"secret|password|passwd|pwd|token|api[-_]?key|access[-_]?key|"
    r"private[-_]?key|credential|auth|dsn|cookie|session[-_]?id|signing[-_]?key",
    re.I,
)
_REDACTED = "[REDACTED]"
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\](?:[^\x07\x1b]|\x1b(?!\\))*(?:\x07|\x1b\\|$)")
_URI = re.compile(r"(?<![a-zA-Z0-9+.\-])([a-zA-Z][a-zA-Z0-9+.\-]*://[^:\s/@]*:)([^@\s/]+)(@)")
_HEADER = re.compile(r"""(\bauthorization\s*[:=]\s*(?:bearer|basic|token)\s+)([^\s"',;]+)""", re.I)
_COOKIE_HEADER = re.compile(r"\b(?:set-)?cookie[ \t]*:[ \t]*", re.I)
_COOKIE_NAME = re.compile(r"""([^\s;,=:"'{}]++)[ \t]*=[ \t]*""")
_COOKIE_BARE = re.compile(r'[^\s;,"]+')
_COOKIE_SEPARATOR = re.compile(r"[ \t]*([;,])[ \t]*")
# The comma in an HTTP expiry date belongs to this attribute, even in a joined header.
_COOKIE_EXPIRY = re.compile(
    r"(?:[a-z]{3,9},?[ \t]+)?[0-9]{1,2}[- \t]+[a-z]{3}[- \t]+[0-9]{2,4}[ \t]+"
    r'[0-9]{1,2}:[0-9]{2}:[0-9]{2}(?:[ \t]+(?:GMT|UTC|[+-][0-9]{4}))?(?=[\s;,"}]|$)',
    re.I,
)
# Double quotes in a header embedded in a JSON log string are themselves escaped.
_JSON_COOKIE = re.compile(r'\\"(?:[^"\\]++|\\{4}|\\{3}"|\\\\|\\(?!"))*+(?:\\"|(?=["\r\n]|$))')
_JWT = re.compile(r"\beyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]{8,}\b", re.ASCII)
_KEY_TOKEN = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}|"
    r"whsec_[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{20,}|"
    r"hf_[A-Za-z0-9]{20,}|npm_[A-Za-z0-9]{20,}|pypi-[A-Za-z0-9_-]{20,}|"
    r"(?:AKIA|ASIA)[0-9A-Z]{16}|AIza[A-Za-z0-9_-]{35}|"
    r"x(?:ox[baprs]|app)-[A-Za-z0-9-]{10,})(?![\w-])",
    re.ASCII,
)
_PEM = re.compile(r"-----(BEGIN|END) (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
_PEM_BODY = re.compile(r"[A-Za-z0-9+/]+={0,2}")
_PEM_MASK = "[REDACTED_PRIVATE_KEY]"
_PEM_WIDTHS = {64, 70, 76}
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")
# Match only key and separator. Skipping the value of an ordinary key would
# miss sensitive assignments inside nested JSON and query strings.
_KEY = re.compile(
    r"""(?P<quote>["'])(?P<name>[^"'\\]*)(?P=quote)\s*[:=]\s*"""
    r"""|(?<![^\s,;{}&:"'=])(?P<bare>[^\s,;{}&:"'=]+)\s*[:=]\s*"""
)
_VALUE = re.compile(r"""(?:"(?:[^"\\]|\\.)*+(?:"|\\?$)|'(?:[^'\\]|\\.)*+(?:'|\\?$)|[^\s&,;}"']+)""")
_JSON = json.JSONDecoder()
_MASKED_HEADER = re.compile(r"(?:bearer|basic|token)\s+\[REDACTED\]", re.I)


def _sensitive(key: str, extra_keys: tuple[str, ...]) -> bool:
    if _SENSITIVE_RE.search(key):
        return True
    if not extra_keys:
        return False
    folded = key.casefold()
    return any(part and part.casefold() in folded for part in extra_keys)


def _looks_like_hex_digest(fragment: str) -> bool:
    return all(ch in _HEX_DIGITS for ch in fragment) and (
        fragment.islower() or fragment.isupper() or fragment.isdigit()
    )


def _is_unanchored_pem_lead(fragment: str, had_prefix: bool) -> bool:
    if len(fragment) in _PEM_WIDTHS:
        return not _looks_like_hex_digest(fragment)
    return (
        not had_prefix and len(fragment) >= 8 and len(fragment) % 4 == 0 and fragment.endswith("=")
    )


def _inline(text: str, extra_keys: tuple[str, ...]) -> str:
    parts: list[str] = []
    position = 0
    copied = 0
    while match := _KEY.search(text, position):
        position = match.end()
        name = match["name"] if match["quote"] else match["bare"]
        if not _sensitive(name, extra_keys):
            continue
        folded_name = name.casefold()
        if folded_name == "authorization" and _MASKED_HEADER.match(text, position):
            continue
        if folded_name in {"cookie", "set-cookie"} and text.startswith(_REDACTED, position):
            continue
        if match["quote"] == '"' and text.startswith(("{", "["), position):
            try:
                _, end = _JSON.raw_decode(text, position)
            except (ValueError, RecursionError):
                end = len(text)
            parts.extend((text[copied:position], '"[REDACTED]"'))
            position = copied = end
            continue
        value = _VALUE.match(text, position)
        if not value:
            continue
        raw = value[0]
        quote = raw[0] if raw[0] in ('"', "'") else ""
        # JSON numbers, booleans and null become a JSON string on redaction.
        if not quote and match["quote"] == '"':
            quote = '"'
        if raw in ('""', "''"):
            continue
        parts.extend((text[copied:position], quote + _REDACTED + quote))
        position = copied = value.end()
    parts.append(text[copied:])
    return "".join(parts)


def _redact_cookies(text: str) -> str:
    """Consume each complete value before removing its name, even for quoted cookies."""
    parts: list[str] = []
    copied = 0
    while header := _COOKIE_HEADER.search(text, copied):
        end = header.end()
        while True:
            if name := _COOKIE_NAME.match(text, end):
                end = name.end()
            if text.startswith('\\"', end):
                value = _JSON_COOKIE.match(text, end)
            elif text.startswith(('"', "'"), end):
                value = _VALUE.match(text, end)
            elif name and name[1].lower() == "expires":
                value = _COOKIE_EXPIRY.match(text, end) or _COOKIE_BARE.match(text, end)
            else:
                value = _COOKIE_BARE.match(text, end)
            if value:
                end = value.end()
            separator = _COOKIE_SEPARATOR.match(text, end)
            if not separator or (
                separator[1] == "," and not _COOKIE_NAME.match(text, separator.end())
            ):
                break
            end = separator.end()
        parts.append(text[copied : header.end()])
        if end > header.end():
            parts.append(_REDACTED)
        copied = end
    if not parts:
        return text
    parts.append(text[copied:])
    return "".join(parts)


def _redact(text: str, extra_keys: tuple[str, ...]) -> str:
    if "://" in text:
        text = _URI.sub(r"\1[REDACTED]\3", text)
    if ":" in text or "=" in text:
        text = _HEADER.sub(r"\1[REDACTED]", text)
        if ":" in text:
            text = _redact_cookies(text)
    if "eyJ" in text:
        text = _JWT.sub("[REDACTED_JWT]", text)
    text = _KEY_TOKEN.sub("[REDACTED_KEY]", text)
    if ":" not in text and "=" not in text:
        return text
    if not extra_keys and not _SENSITIVE_RE.search(text):
        return text
    return _inline(text, extra_keys)


def _terminal(text: str) -> str:
    if "\r" in text:
        text = text.rstrip("\r").rsplit("\r", 1)[-1]
    return _ANSI.sub("", text) if "\x1b" in text else text


def _bounded_line(text: str, extra_keys: tuple[str, ...]) -> tuple[str, bool]:
    text = _redact(text, extra_keys)
    if len(text) > 1000:
        return f"{text[:400]}... [{len(text) - 550} chars truncated] ...{text[-150:]}", True
    return text, False


def _pem_line(text: str, inside: bool) -> tuple[str, bool]:
    """Preserve context outside private-key boundaries, including inline PEM values."""
    parts: list[str] = []
    start = 0
    for marker in _PEM.finditer(text):
        if marker[1] == "BEGIN":
            if not inside:
                parts.append(text[start : marker.start()])
            inside = True
        else:
            # A window may start partway through the key, before its closing marker.
            inside = False
        if not parts or parts[-1] != _PEM_MASK:
            parts.append(_PEM_MASK)
        start = marker.end()
    if not inside:
        parts.append(text[start:])
    return "".join(parts), inside


def sanitize_line(text: str, extra_keys: tuple[str, ...] = ()) -> str:
    """Apply terminal overwrites, redact credentials, then enforce the line limit."""
    text = _terminal(text)
    if "PRIVATE KEY" in text:
        text, _ = _pem_line(text, False)
    return _bounded_line(text, extra_keys)[0]


def sanitize_log_lines(lines: list[str], extra_keys: tuple[str, ...] = ()) -> list[str]:
    """Keep the original timestamp spelling and separator for text consumers."""
    records = sanitize_log_records(lines, extra_keys)
    return [
        raw[: record.prefix_length] + record.content
        for raw, record in zip(lines, records, strict=True)
    ]


def sanitize_log_records(lines: list[str], extra_keys: tuple[str, ...] = ()) -> list[LogRecord]:
    """Redact the entire window before filtering, including clipped PEM spans."""
    output: list[LogRecord] = []
    inside = False
    leading_fragment = False
    after_short_or_padded = False
    possible_start = 0
    for index, line in enumerate(lines):
        stamp, nanos, content = split_timestamp_ns(line)
        text = _terminal(content)
        fragment = text.strip()
        had_prefix = False
        if " " in fragment and "PRIVATE KEY" not in fragment:
            # Some applications prepend a log level to every PEM line. Only count
            # the suffix as a possible body if it looks wrapped, padded, or finishes
            # an active candidate PEM span.
            suffix = fragment.rsplit(" ", 1)[1]
            is_padded_b64 = len(suffix) >= 8 and len(suffix) % 4 == 0 and suffix.endswith("=")
            is_short_tail = (
                not after_short_or_padded
                and (inside or leading_fragment or index > possible_start)
                and len(suffix) >= 4
                and len(suffix) % 4 == 0
                and _PEM_BODY.fullmatch(suffix) is not None
            )
            if len(suffix) in _PEM_WIDTHS or is_padded_b64 or is_short_tail:
                fragment = suffix
                had_prefix = True
        is_candidate_body = (
            not after_short_or_padded
            and _PEM_BODY.fullmatch(fragment) is not None
            and (inside or len(fragment) in _PEM_WIDTHS or len(fragment) % 4 == 0)
        )
        if is_candidate_body:
            # A tail may exclude BOTH delimiters. A typical leading PEM body line
            # is wrapped at 64 (PEM) or 70/76 characters (OpenSSH/older encoders).
            if index == 0:
                leading_fragment = _is_unanchored_pem_lead(fragment, had_prefix)
            if inside or leading_fragment:
                text = _PEM_MASK
            if fragment.endswith("=") or len(fragment) not in _PEM_WIDTHS:
                leading_fragment = False
                if not inside:
                    after_short_or_padded = True
        else:
            leading_fragment = False
            after_short_or_padded = False
            if "PRIVATE KEY" in text and (marker := _PEM.search(text)):
                if marker[1] == "END" and not inside:
                    # A footer proves that the preceding run was clipped key material,
                    # even when its short final line did not resemble a complete block.
                    for i in range(possible_start, index):
                        output[i].content = _PEM_MASK
                        output[i].shortened = False
                text, inside = _pem_line(text, inside)
            elif inside:
                text = _PEM_MASK
            possible_start = index + 1
        cleaned, shortened = _bounded_line(text, extra_keys)
        output.append(LogRecord(stamp, nanos, cleaned, shortened, len(line) - len(content)))
    return output


def sanitize_env(key: str, value: str, extra_keys: tuple[str, ...] = ()) -> EnvEntry:
    """Mask sensitive keys, including credentials embedded in otherwise ordinary values."""
    terminal_clean = _ANSI.sub("", value) if "\x1b" in value else value
    if value and (_sensitive(key, extra_keys) or _PEM.search(terminal_clean)):
        return EnvEntry(key=key, value=_REDACTED, redacted=True)
    if "\n" in terminal_clean:
        # A PEM body copied without its delimiters still has recognizably wrapped
        # base64 lines. Check consecutive lines before clipping the environment value.
        lines = terminal_clean.strip().splitlines()
        first = lines[0].strip() if lines else ""
        if (
            len(lines) > 1
            and len(first) in _PEM_WIDTHS
            and not _looks_like_hex_digest(first)
            and all(_PEM_BODY.fullmatch(line.strip()) for line in lines[:2])
        ):
            return EnvEntry(key=key, value=_REDACTED, redacted=True)
    cleaned = _redact(terminal_clean, extra_keys)
    return EnvEntry(key=key, value=cleaned[:120], redacted=cleaned != terminal_clean)
