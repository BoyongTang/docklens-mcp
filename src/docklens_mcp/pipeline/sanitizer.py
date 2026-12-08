"""Clean individual physical lines before parsing, clustering or slicing."""

from __future__ import annotations

import json
import re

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
    r"AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,})(?![\w-])",
    re.ASCII,
)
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


def sanitize_line(text: str, extra_keys: tuple[str, ...] = ()) -> str:
    """Apply terminal overwrites, redact credentials, then enforce the line limit."""
    if "\r" in text:
        text = text.rstrip("\r").rsplit("\r", 1)[-1]
    text = _redact(_ANSI.sub("", text), extra_keys)
    if len(text) > 1000:
        return f"{text[:400]}... [{len(text) - 550} chars truncated] ...{text[-150:]}"
    return text


def sanitize_env(key: str, value: str, extra_keys: tuple[str, ...] = ()) -> EnvEntry:
    """Mask sensitive keys, including credentials embedded in otherwise ordinary values."""
    if value and _sensitive(key, extra_keys):
        return EnvEntry(key=key, value=_REDACTED, redacted=True)
    terminal_clean = _ANSI.sub("", value)
    cleaned = _redact(terminal_clean, extra_keys)
    return EnvEntry(key=key, value=cleaned[:120], redacted=cleaned != terminal_clean)
