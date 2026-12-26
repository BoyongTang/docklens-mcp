"""Pack structured diagnostic evidence into a deterministic compact-JSON budget."""

from __future__ import annotations

import math
from typing import TypeVar

from docklens_mcp.schemas import (
    UNTRUSTED_DATA_NOTICE,
    ErrorCluster,
    LogDiagnosisData,
    LogSeverity,
    ResponseMeta,
    ToolEnvelope,
    TruncationMeta,
)

T = TypeVar("T")
_LEVELS: tuple[LogSeverity, ...] = ("fatal", "error", "warn", "info", "debug")
ROUTINE_HINT = (
    "No warnings or errors. Showing recent routine logs. Try min_level='{level}' or widen since."
)


def _ascii_chars(text: str) -> int:
    if text.isascii():
        return len(text)
    try:
        return len(text.encode("ascii", "ignore"))
    except UnicodeEncodeError:
        return sum(ch.isascii() for ch in text)


def estimate_tokens(text: str) -> int:
    """Apply the SPEC's character-based estimate to exactly the supplied text."""
    ascii_count = _ascii_chars(text)
    return math.ceil(ascii_count / 3.5 + (len(text) - ascii_count) * 1.2)


def with_token_count(envelope: ToolEnvelope[T]) -> ToolEnvelope[T]:
    """Count the full serialized envelope, including the digits of the count itself."""
    seed = envelope.meta.estimated_tokens if envelope.meta.estimated_tokens > 0 else 100
    meta = envelope.meta.model_copy(update={"estimated_tokens": seed})
    result = envelope.model_copy(update={"meta": meta})
    wire = result.model_dump_json()
    seed_digits = len(str(seed))
    ascii_base = _ascii_chars(wire) - seed_digits
    non_ascii_cost = (len(wire) - ascii_base - seed_digits) * 1.2
    measured = math.ceil((ascii_base + seed_digits) / 3.5 + non_ascii_cost)
    while (
        updated := math.ceil((ascii_base + len(str(measured))) / 3.5 + non_ascii_cost)
    ) != measured:
        measured = updated
    meta.estimated_tokens = measured
    return result


def _candidates(
    clusters: list[ErrorCluster], min_level: LogSeverity, routine_hint: str
) -> tuple[list[ErrorCluster], str | None]:
    ordered: list[ErrorCluster] = []
    for level in _LEVELS[: _LEVELS.index(min_level) + 1]:
        group = sorted(
            (cluster for cluster in clusters if cluster.severity == level),
            key=lambda cluster: (cluster.first_seen is None, cluster.first_seen),
        )
        ordered.extend(group[:2])
        ordered.extend(sorted(group[2:], key=lambda cluster: -cluster.count))
    if min_level == "warn" and clusters and not ordered:
        # If the window contains only debug records, preserve their true severity.
        routine = [cluster for cluster in clusters if cluster.severity == "info"] or clusters
        recent = sorted(routine, key=lambda c: (c.last_seen is not None, c.last_seen))[-3:]
        return recent[::-1], routine_hint.format(level=routine[0].severity)
    return ordered, None


def budget_log_diagnosis(
    data: LogDiagnosisData,
    *,
    token_budget: int,
    min_level: LogSeverity = "warn",
    runtime_endpoint: str | None = None,
    raw_bytes_capped: bool = False,
    lines_shortened: bool = False,
    routine_hint: str = ROUTINE_HINT,
    notice: str = UNTRUSTED_DATA_NOTICE,
    short_notice: str = UNTRUSTED_DATA_NOTICE,
) -> ToolEnvelope[LogDiagnosisData]:
    """Return a new envelope with the highest-priority clusters that fit the budget."""
    if not 300 <= token_budget <= 4000:
        raise ValueError("token_budget must be between 300 and 4000")
    candidates, hint = _candidates(data.clusters, min_level, routine_hint)
    packed = data.model_copy(update={"clusters": []})
    truncation = TruncationMeta(
        is_truncated=raw_bytes_capped or lines_shortened, raw_bytes_capped=raw_bytes_capped
    )
    meta = ResponseMeta(
        runtime_endpoint=runtime_endpoint,
        estimated_tokens=0,
        token_budget=token_budget,
        truncation=truncation,
        next_hint=hint,
        untrusted_data_notice=notice,
    )
    response = ToolEnvelope[LogDiagnosisData](ok=True, data=packed, meta=meta)

    # Keep the fixed notice and at least the core of the first record, even when a
    # caller supplies an unusually long container identifier or endpoint URI.
    if candidates:
        truncation.omitted_items = len(candidates) - 1
        first = candidates[0]
        packed.clusters.append(
            first.model_copy(update={"sample": first.sample[:1], "template": first.template[:1]})
        )
    if with_token_count(response).meta.estimated_tokens > token_budget:
        meta.runtime_endpoint = None
        truncation.is_truncated = True
        if with_token_count(response).meta.estimated_tokens > token_budget:
            packed.container = packed.container[:24]
        if with_token_count(response).meta.estimated_tokens > token_budget:
            meta.untrusted_data_notice = short_notice
        if hint and with_token_count(response).meta.estimated_tokens > token_budget:
            # Localized prose can exceed the minimum budget. Keep a usable parameter
            # even when only debug records were present.
            meta.next_hint = f"min_level='{candidates[0].severity}'"
    packed.clusters.clear()
    base_truncated = truncation.is_truncated

    def keep(count: int) -> ToolEnvelope[LogDiagnosisData]:
        packed.clusters = candidates[:count]
        omitted = len(candidates) - count
        truncation.omitted_items = omitted
        truncation.is_truncated = base_truncated or omitted > 0
        return with_token_count(response)

    if not candidates:
        return keep(0)
    # Bound serialization by the usable prefix even when all 20,000 rows are unique.
    # Try small windows in one pass, then double until the first overflow.
    low, high = 0, min(8, len(candidates))
    while True:
        trial = keep(high)
        if trial.meta.estimated_tokens > token_budget:
            break
        if high == len(candidates):
            return trial
        low, high = high, min(high * 2, len(candidates))

    high -= 1
    if low or (high and keep(1).meta.estimated_tokens <= token_budget):
        low = max(low, 1)
        while low < high:
            mid = (low + high + 1) // 2
            if keep(mid).meta.estimated_tokens <= token_budget:
                low = mid
            else:
                high = mid - 1
        return keep(low)

    # Even one full cluster exceeded the tight budget; shrink its text fields dynamically.
    primary = candidates[0]
    truncation.omitted_items = len(candidates) - 1
    truncation.is_truncated = True
    low, high = 0, min(120, max(len(primary.template), len(primary.sample)))
    while low < high:
        size = (low + high + 1) // 2
        packed.clusters = [
            primary.model_copy(
                update={"template": primary.template[:size], "sample": primary.sample[:size]}
            )
        ]
        if with_token_count(response).meta.estimated_tokens <= token_budget:
            low = size
        else:
            high = size - 1
    packed.clusters = [
        primary.model_copy(
            update={"template": primary.template[:low], "sample": primary.sample[:low]}
        )
    ]
    return with_token_count(response)
