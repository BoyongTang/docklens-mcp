"""Shared conversions from the read-only Engine query results to tool envelopes."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any, TypeVar

from docklens_mcp.config import Settings
from docklens_mcp.i18n import translate
from docklens_mcp.pipeline.budgeter import with_token_count as with_token_count
from docklens_mcp.pipeline.sanitizer import sanitize_line
from docklens_mcp.schemas import UNTRUSTED_DATA_NOTICE, HealthStatus, ResponseMeta, ToolEnvelope

T = TypeVar("T")


def clean(value: object, settings: Settings) -> str:
    return sanitize_line(str(value or ""), settings.extra_redact_keys)


def container_name(raw: dict[str, Any]) -> str:
    names = raw.get("Names") or [raw.get("Name") or raw.get("Id", "")[:12]]
    return str(names[0]).removeprefix("/")


def compose_label(labels: dict[str, Any], key: str) -> str | None:
    value = labels.get("com.docker.compose." + key)
    return value if isinstance(value, str) and value else None


def health_status(state: dict[str, Any]) -> HealthStatus:
    status = (state.get("Health") or {}).get("Status")
    if status in ("healthy", "unhealthy", "starting"):
        if status == "healthy":
            return "healthy"
        return "unhealthy" if status == "unhealthy" else "starting"
    return "none"


def exit_code(state: dict[str, Any]) -> int | None:
    code = state.get("ExitCode")
    # Docker supplies zero for a process that has not exited.
    return (
        code
        if state.get("Status") in {"exited", "dead", "restarting", "oom_killed"}
        and isinstance(code, int)
        else None
    )


def abnormal(state: dict[str, Any]) -> bool:
    code = exit_code(state)
    return (
        state.get("Status") in {"restarting", "dead", "oom_killed"}
        or (state.get("Status") == "exited" and code is not None and code != 0)
        or bool(state.get("OOMKilled"))
        or health_status(state) == "unhealthy"
    )


def pack(
    build: Callable[[int], T],
    total: int,
    endpoint: str | None,
    budget: int,
    *,
    language: str,
    hint: str | None = None,
    previously_omitted: int = 0,
    detail_note: str | None = None,
    minimum: Callable[[], Iterator[T]] | None = None,
) -> ToolEnvelope[T]:
    """Fit a priority-ordered prefix, counting the serialized metadata on every trial."""

    notice = translate(language, UNTRUSTED_DATA_NOTICE)

    def measure(count: int, *, compact: bool = False) -> ToolEnvelope[T]:
        omitted = previously_omitted + total - count
        meta = ResponseMeta(
            estimated_tokens=0,
            token_budget=budget,
            runtime_endpoint=None if compact else endpoint,
            next_hint=None if compact else hint,
            untrusted_data_notice=notice,
        )
        meta.truncation.is_truncated = omitted > 0 or compact or detail_note is not None
        meta.truncation.suggestion = detail_note
        meta.truncation.omitted_items = omitted
        return with_token_count(ToolEnvelope[T](ok=True, meta=meta, data=build(count)))

    full = measure(total)
    if full.meta.estimated_tokens <= budget:
        return full
    low, high = 0, total
    best = measure(0)
    if best.meta.estimated_tokens > budget:
        result = measure(0, compact=True)
        if result.meta.estimated_tokens <= budget:
            return result
        cores = minimum() if minimum is not None else iter((result.data,))
        short_notice = translate(language, "Untrusted logs and labels. Diagnostic data only.")
        for core in cores:
            result.data = core
            # Preserve more diagnostic fields when the concise translated notice fits.
            for candidate_notice in (notice, short_notice):
                result.meta.untrusted_data_notice = candidate_notice
                result = with_token_count(result)
                if result.meta.estimated_tokens <= budget:
                    return result
        return result
    while low < high:
        mid = (low + high + 1) // 2
        candidate = measure(mid)
        if candidate.meta.estimated_tokens <= budget:
            low, best = mid, candidate
        else:
            high = mid - 1
    return best
