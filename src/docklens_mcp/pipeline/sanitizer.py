"""Clean individual physical lines before parsing, clustering or slicing."""

from __future__ import annotations

import json
import re

from docklens_mcp.pipeline.parser import LogRecord, split_timestamp_ns
from docklens_mcp.schemas import EnvEntry

_SENSITIVE = (
    "secret",
    "password",
    "passwd",
    "pwd",
    "token",
    "api_key",
    "apikey",
    "access_key",
    "private_key",
    "client_secret",
    "credential",
    "auth",
    "dsn",
    "cookie",
    "session_id",
    "signing_key",
)
_REDACTED = "[REDACTED]"
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\](?:[^\x07\x1b]|\x1b(?!\\))*(?:\x07|\x1b\\|$)")
_URI = re.compile(r"(?<![a-zA-Z0-9+.\-])([a-zA-Z][a-zA-Z0-9+.\-]*://[^:\s/@]*:)([^@\s/]+)(@)")
_HEADER = re.compile(r"""(\bauthorization\s*[:=]\s*(?:bearer|basic|token)\s+)([^\s"',;]+)""", re.I)
_JWT = re.compile(r"\beyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]{8,}\b", re.ASCII)
_KEY_TOKEN = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|(?:AKIA|ASIA)[0-9A-Z]{16}|"
    r"AIza[A-Za-z0-9_-]{35}|xox[baprs]-[A-Za-z0-9-]{10,})(?![\w-])",
    re.ASCII,
)
_PEM = re.compile(r"-----(BEGIN|END) (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
_PEM_BODY = re.compile(r"[A-Za-z0-9+/]+={0,2}")
_PEM_MASK = "[REDACTED_PRIVATE_KEY]"
_PEM_WIDTHS = {64, 70, 76}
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
    folded = key.casefold()
    return any(part in folded for part in _SENSITIVE) or any(
        part and part.casefold() in folded for part in extra_keys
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
        if name.casefold() == "authorization" and _MASKED_HEADER.match(text, position):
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


def _redact(text: str, extra_keys: tuple[str, ...]) -> str:
    text = _URI.sub(r"\1[REDACTED]\3", text)
    text = _HEADER.sub(r"\1[REDACTED]", text)
    text = _JWT.sub("[REDACTED_JWT]", text)
    text = _KEY_TOKEN.sub("[REDACTED_KEY]", text)
    return _inline(text, extra_keys)


def _terminal(text: str) -> str:
    if "\r" in text:
        text = text.rstrip("\r").rsplit("\r", 1)[-1]
    return _ANSI.sub("", text)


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
    possible_start = 0
    for index, line in enumerate(lines):
        stamp, nanos, content = split_timestamp_ns(line)
        text = _terminal(content)
        fragment = text.strip()
        if " " in fragment and "PRIVATE KEY" not in fragment:
            # Some applications prepend a log level to every PEM line. Only count
            # the suffix as a possible body if it looks wrapped or padded.
            suffix = fragment.rsplit(" ", 1)[1]
            if len(suffix) in _PEM_WIDTHS or suffix.endswith("="):
                fragment = suffix
        if _PEM_BODY.fullmatch(fragment):
            # A tail may exclude BOTH delimiters. A typical leading PEM body line
            # is wrapped at 64 (PEM) or 70/76 characters (OpenSSH/older encoders).
            if index == 0:
                leading_fragment = len(fragment) in _PEM_WIDTHS or fragment.endswith("=")
            if inside or leading_fragment:
                text = _PEM_MASK
            if fragment.endswith("=") or len(fragment) not in _PEM_WIDTHS:
                leading_fragment = False
        else:
            leading_fragment = False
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
    terminal_clean = _ANSI.sub("", value)
    if value and (_sensitive(key, extra_keys) or _PEM.search(terminal_clean)):
        return EnvEntry(key=key, value=_REDACTED, redacted=True)
    if "\n" in terminal_clean:
        # A PEM body copied without its delimiters still has recognizably wrapped
        # base64 lines. Check consecutive lines before clipping the environment value.
        lines = terminal_clean.strip().splitlines()
        if (
            len(lines) > 1
            and len(lines[0]) in _PEM_WIDTHS
            and all(_PEM_BODY.fullmatch(line.strip()) for line in lines[:2])
        ):
            return EnvEntry(key=key, value=_REDACTED, redacted=True)
    cleaned = _redact(terminal_clean, extra_keys)
    return EnvEntry(key=key, value=cleaned[:120], redacted=cleaned != terminal_clean)
