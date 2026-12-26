"""Parse sanitized Docker log lines into bounded, timestamped logical events."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from docklens_mcp.schemas import LogSeverity

# Consume exactly the Docker separator so indentation in stack frames survives.
_PREFIX = re.compile(
    r"^(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})"
    r"(?P<fraction>\.[0-9]+)?(?P<zone>Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])[ \t]"
)
_FRAME_CONTINUATION = re.compile(r'^(?:[ \t]|File "|at |Caused by:|\.\.\. \d+ more)')
_BLOCK_HEADER = re.compile(r"^(?:goroutine \d+|stack backtrace:)")
_EXCEPTION_LINE = re.compile(r"^[\w.]+(?:Error|Exception):")
_TRACEBACK_HEADER = "Traceback (most recent call last):"
_CHAIN_BRIDGE = (
    "During handling of the above exception, another exception occurred:",
    "The above exception was the direct cause of the following exception:",
)
_LEVELS: dict[str, LogSeverity] = {
    "fatal": "fatal",
    "critical": "fatal",
    "crit": "fatal",
    "panic": "fatal",
    "emerg": "fatal",
    "error": "error",
    "err": "error",
    "exception": "error",
    "severe": "error",
    "warn": "warn",
    "warning": "warn",
    "info": "info",
    "information": "info",
    "debug": "debug",
    "trace": "debug",
    "verbose": "debug",
}
_SIGNALS: tuple[tuple[LogSeverity, re.Pattern[str]], ...] = (
    ("fatal", re.compile(r"\b(?:fatal|critical|crit|panic|emerg)\b", re.I)),
    (
        "error",
        re.compile(
            r"(?i:\b(?:error|err|exception|traceback|segfault)\b)|"
            r"\b[A-Z][A-Za-z0-9]*(?:Error|Exception):"
        ),
    ),
    ("warn", re.compile(r"\b(?:warn|warning)\b", re.I)),
    ("debug", re.compile(r"\b(?:debug|trace)\b", re.I)),
)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)
_PINO: dict[int, LogSeverity] = {
    10: "debug",
    20: "debug",
    30: "info",
    40: "warn",
    50: "error",
    60: "fatal",
}
_PYTHON: dict[int, LogSeverity] = {
    10: "debug",
    20: "info",
    30: "warn",
    40: "error",
    50: "fatal",
}
_OTEL: tuple[LogSeverity, ...] = ("debug", "debug", "info", "warn", "error", "fatal")


@dataclass(slots=True)
class LogRecord:
    """One physical line with Docker's timestamp separated from the sanitized payload."""

    timestamp: datetime | None
    nanos: int | None
    content: str
    shortened: bool
    prefix_length: int


@dataclass(frozen=True, slots=True)
class LogEvent:
    first_seen: str | None
    last_seen: str | None
    severity: LogSeverity
    text: str
    folded_frames: int = 0


def split_timestamp_ns(line: str) -> tuple[datetime | None, int | None, str]:
    match = _PREFIX.match(line)
    if not match:
        return None, None, line
    fraction = (match["fraction"] or "")[1:]
    try:
        stamp = datetime.fromisoformat(match[0].rstrip())
        if stamp.tzinfo is not UTC:
            stamp = stamp.astimezone(UTC)
    except (ValueError, OverflowError):
        return None, None, line
    # Docker emits nanoseconds. Keep them for the 50 ms decision, before display rounding.
    nanos = ((stamp - _EPOCH) // _MICROSECOND) * 1000 + int(fraction[6:9].ljust(3, "0"))
    return stamp, nanos, line[match.end() :]


def split_timestamp(line: str) -> tuple[datetime | None, str]:
    stamp, _, content = split_timestamp_ns(line)
    return stamp, content


def utc_millis(value: datetime) -> str:
    """Format an offset-aware instant for the wire."""
    if value.tzinfo is None:
        raise ValueError("An explicit UTC offset is required")
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _structured_level(record: dict[str, object]) -> LogSeverity | None:
    """Prefer explicit labels. Only interpret numbers in a recognized logging format."""
    for key in ("level", "severity", "lvl", "levelname", "severityText", "severity_text"):
        label = record.get(key)
        if isinstance(label, str) and (level := _LEVELS.get(label.lower())):
            return level
    for key in ("severityNumber", "severity_number", "levelno", "severity", "level"):
        value = record.get(key)
        if not isinstance(value, int) or isinstance(value, bool):
            continue
        if key == "levelno":
            return _PYTHON.get(value)
        if key == "level":
            # Pino/Bunyan use level + msg. Bare integers have no universal ordering.
            return _PINO.get(value) if "msg" in record else None
        if 1 <= value <= 24 and (key != "severity" or value > 7):
            # Some exporters shorten severityNumber to severity. Keep 0..7 ambiguous.
            return _OTEL[(value - 1) // 4]
    return None


def _severity(first: str, last: str) -> LogSeverity:
    if first.lstrip().startswith("{"):
        try:
            record = json.loads(first)
        except (ValueError, RecursionError):
            record = None
        if isinstance(record, dict) and (level := _structured_level(record)):
            return level
    evidence = first + "\n" + last
    for level, signal in _SIGNALS:
        if signal.search(evidence):
            return level
    return "info"


def _event(contents: list[str], stamps: list[datetime]) -> LogEvent:
    folded = len(contents) - 7 if len(contents) > 10 else 0
    text = contents
    if folded:
        text = [*contents[:3], f"... [{folded} intermediate frames folded] ...", *contents[-4:]]
    return LogEvent(
        first_seen=utc_millis(min(stamps)) if stamps else None,
        last_seen=utc_millis(max(stamps)) if stamps else None,
        severity=_severity(contents[0], contents[-1]),
        text="\n".join(text),
        folded_frames=folded,
    )


def parse_events(lines: Iterable[str | LogRecord]) -> list[LogEvent]:
    events: list[LogEvent] = []
    contents: list[str] = []
    stamps: list[datetime] = []
    previous_ns: int | None = None
    has_frames = False
    has_traceback = False
    has_panic = False
    terminated = False
    awaiting_chain = False
    pending_blank: tuple[datetime | None, int | None] | None = None

    def _flush() -> None:
        nonlocal contents, stamps, has_frames, has_traceback, has_panic, terminated, awaiting_chain
        events.append(_event(contents, stamps))
        contents, stamps = [], []
        has_frames = has_traceback = has_panic = terminated = awaiting_chain = False

    def _continues(content: str) -> bool:
        nonlocal has_frames, has_traceback, has_panic, terminated, awaiting_chain
        if _FRAME_CONTINUATION.match(content):
            has_frames = True
            awaiting_chain = False
            return True
        if content in _CHAIN_BRIDGE and has_frames:
            has_traceback = False
            terminated = False
            awaiting_chain = True
            return True
        if awaiting_chain and content == "":
            return True
        if content == _TRACEBACK_HEADER and not has_traceback and not terminated:
            has_frames = True
            has_traceback = True
            awaiting_chain = False
            return True
        if content.startswith("panic:") and not has_panic and not terminated:
            has_frames = True
            has_panic = True
            awaiting_chain = False
            return True
        if _BLOCK_HEADER.match(content) and not terminated:
            has_frames = True
            awaiting_chain = False
            return True
        if has_frames and not terminated and _EXCEPTION_LINE.match(content):
            terminated = True
            awaiting_chain = False
            return True
        return False

    for line in lines:
        if isinstance(line, LogRecord):
            stamp, nanos, content = line.timestamp, line.nanos, line.content
        else:
            stamp, nanos, content = split_timestamp_ns(line)
        close = nanos is None or previous_ns is None or abs(nanos - previous_ns) <= 50_000_000
        if pending_blank is not None:
            blank_stamp, blank_ns = pending_blank
            pending_blank = None
            if len(contents) < 149 and close and content in _CHAIN_BRIDGE:
                contents.append("")
                if blank_stamp is not None:
                    stamps.append(blank_stamp)
            else:
                _flush()
                contents.append("")
                if blank_stamp is not None:
                    stamps.append(blank_stamp)
                close = nanos is None or blank_ns is None or abs(nanos - blank_ns) <= 50_000_000
        if contents and terminated and content == "" and close and len(contents) < 150:
            pending_blank = (stamp, nanos)
            previous_ns = nanos
            continue
        if contents and (len(contents) >= 150 or not close or not _continues(content)):
            _flush()
        if not contents:
            has_traceback = content == _TRACEBACK_HEADER
            has_panic = content.startswith("panic:")
            has_frames = (
                has_traceback
                or has_panic
                or bool(_FRAME_CONTINUATION.match(content) or _BLOCK_HEADER.match(content))
            )
        contents.append(content)
        if stamp is not None:
            stamps.append(stamp)
        previous_ns = nanos
    if pending_blank is not None:
        _flush()
        blank_stamp, _ = pending_blank
        contents.append("")
        if blank_stamp is not None:
            stamps.append(blank_stamp)
    if contents:
        events.append(_event(contents, stamps))
    return events
