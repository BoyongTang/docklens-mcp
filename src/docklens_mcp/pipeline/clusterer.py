"""Aggregate equivalent log events while retaining their first sanitized sample."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from ipaddress import ip_address

from docklens_mcp.pipeline.parser import LogEvent
from docklens_mcp.schemas import ErrorCluster, LogSeverity

_TIMESTAMP = re.compile(
    r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:[.,][0-9]+)?(?:Z|[+-][0-9]{2}:?[0-9]{2})?\b"
)
_UUID = re.compile(r"\b[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}\b", re.I | re.ASCII)
_ADDRESS = re.compile(
    r"(?<!\w)(?:\[(?P<bracketed>[0-9a-f:.]+)\](?::[0-9]{1,5})?|"
    r"(?P<bare>(?:[0-9a-f]+[.:][0-9a-f:.]+|::[0-9a-f:.]*)))(?!\w)",
    re.I | re.ASCII,
)
_HEX = re.compile(r"\b(?:0x[0-9a-f]+|[0-9a-f]{8,64})\b", re.I | re.ASCII)
_NUMBER = re.compile(r"\b[0-9]+(?:\.[0-9]+)?(?:[a-zA-Zµμ]+)?\b%?")


def _mask_address(match: re.Match[str]) -> str:
    host = match["bracketed"] or match["bare"]
    suffix = ""
    if not match["bracketed"]:
        # A sentence-ending full stop is punctuation, even immediately after an IP.
        host = host.rstrip(".")
        suffix = match[0][len(host) :]
        if "." in host and host.count(":") == 1:
            host, _, port = host.partition(":")
            if not port.isdecimal():
                return match[0]
    try:
        ip_address(host)
    except ValueError:
        return match[0]
    return "{IP}" + suffix


def normalize_template(text: str) -> str:
    text = _TIMESTAMP.sub("{TS}", text)
    text = _UUID.sub("{UUID}", text)
    text = _ADDRESS.sub(_mask_address, text)
    text = _HEX.sub("{HEX}", text)
    return _NUMBER.sub("{NUM}", text)


def cluster_events(events: Iterable[LogEvent]) -> list[ErrorCluster]:
    clusters: dict[tuple[LogSeverity, str], ErrorCluster] = {}
    sequence: Counter[LogSeverity] = Counter()
    for event in events:
        template = normalize_template(event.text)
        key = (event.severity, template)
        if key not in clusters:
            sequence[event.severity] += 1
            clusters[key] = ErrorCluster(
                cluster_id=f"{event.severity[0].upper()}{sequence[event.severity]:02d}",
                severity=event.severity,
                count=1,
                first_seen=event.first_seen,
                last_seen=event.last_seen,
                template=template[:300],
                sample=event.text[:500],
                folded_frames=event.folded_frames,
            )
            continue
        cluster = clusters[key]
        cluster.count += 1
        if event.first_seen and (not cluster.first_seen or event.first_seen < cluster.first_seen):
            cluster.first_seen = event.first_seen
        if event.last_seen and (not cluster.last_seen or event.last_seen > cluster.last_seen):
            cluster.last_seen = event.last_seen
    return list(clusters.values())
