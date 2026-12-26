from __future__ import annotations

import math

import pytest

from docklens_mcp.pipeline import budgeter
from docklens_mcp.pipeline.budgeter import budget_log_diagnosis, estimate_tokens, with_token_count
from docklens_mcp.schemas import (
    UNTRUSTED_DATA_NOTICE,
    ErrorCluster,
    LogDiagnosisData,
    LogSeverity,
    ResponseMeta,
    ToolEnvelope,
)


def cluster(
    ordinal: int, severity: LogSeverity = "error", count: int = 1, text: str = "connection lost"
) -> ErrorCluster:
    stamp = f"2026-12-08T12:{ordinal // 60:02}:{ordinal % 60:02}.010Z"
    return ErrorCluster(
        cluster_id=f"{severity[0].upper()}{ordinal:02}",
        severity=severity,
        count=count,
        first_seen=stamp,
        last_seen=stamp,
        template=text,
        sample=text,
    )


def diagnosis(*clusters: ErrorCluster, container: str = "worker") -> LogDiagnosisData:
    counts: dict[LogSeverity, int] = {"fatal": 0, "error": 0, "warn": 0, "info": 0, "debug": 0}
    times = [c.first_seen for c in clusters if c.first_seen]
    for c in clusters:
        counts[c.severity] += c.count
    return LogDiagnosisData(
        container=container,
        scanned_lines=sum(counts.values()),
        parsed_events=sum(counts.values()),
        time_range=(min(times, default=None), max(times, default=None)),
        level_counts=counts,
        clusters=list(clusters),
    )


def assert_fits(result: ToolEnvelope[LogDiagnosisData], budget: int) -> None:
    wire = result.model_dump_json()
    validated = ToolEnvelope[LogDiagnosisData].model_validate_json(wire)
    ascii_count = sum(ord(ch) < 128 for ch in wire)
    expected = math.ceil(ascii_count / 3.5 + (len(wire) - ascii_count) * 1.2)
    assert validated == result
    assert validated.meta.estimated_tokens == expected <= budget
    assert validated.meta.untrusted_data_notice == UNTRUSTED_DATA_NOTICE


@pytest.mark.parametrize(("text", "count"), [("", 0), ("abcdefg", 2), ("abc文", 3), ("你好", 3)])
def test_estimator(text: str, count: int) -> None:
    assert estimate_tokens(text) == count


def test_count_is_self_inclusive_and_pure() -> None:
    envelope = ToolEnvelope[str](ok=True, data="x" * 3400, meta=ResponseMeta(estimated_tokens=0))
    measured = with_token_count(envelope)
    assert measured.meta.estimated_tokens == estimate_tokens(measured.model_dump_json())
    assert measured.meta.estimated_tokens >= 1000
    assert with_token_count(measured) == measured
    assert envelope.meta.estimated_tokens == 0
    # Lone UTF-16 surrogates still fall back cleanly in estimate_tokens.
    assert estimate_tokens("abc\ud800") == 3


def test_full_budget_is_usable_without_artificial_reserve_waste() -> None:
    # Two clusters totaling ~280 tokens must both fit inside a 300-token budget
    # instead of losing the second cluster to an obsolete 80-token reserve.
    data = diagnosis(cluster(1, text="alpha failure"), cluster(2, text="beta failure"))
    result = budget_log_diagnosis(data, token_budget=300)
    assert_fits(result, 300)
    assert result.data is not None
    assert [c.cluster_id for c in result.data.clusters] == ["E01", "E02"]
    assert not result.meta.truncation.is_truncated
    assert result.meta.truncation.omitted_items == 0


def test_earliest_two_then_frequency_within_global_severity() -> None:
    events = [
        cluster(1, "warn", 1000),
        cluster(9, "error", 999),
        cluster(6, "error", 6),
        cluster(3, "fatal"),
        cluster(2, "error", 1),
        cluster(7, "error", 7),
        cluster(0, "debug"),
    ]
    result = budget_log_diagnosis(diagnosis(*events), token_budget=1200)
    assert result.data is not None
    assert [c.cluster_id for c in result.data.clusters] == [
        "F03",
        "E02",
        "E06",
        "E09",
        "E07",
        "W01",
    ]
    assert not result.meta.truncation.is_truncated
    assert result.meta.next_hint is None
    assert_fits(result, 1200)


@pytest.mark.parametrize("budget", [300, 800, 1200, 4000])
def test_prefix_budget_includes_escaped_json_and_omissions(budget: int) -> None:
    data = diagnosis(*(cluster(i, count=i, text='错误\\"\n' * 8) for i in range(1, 51)))
    original = data.model_dump_json()
    result = budget_log_diagnosis(
        data,
        token_budget=budget,
        runtime_endpoint="unix:///var/run/docker.sock",
        raw_bytes_capped=True,
    )
    assert_fits(result, budget)
    assert result.data is not None
    ids = [c.cluster_id for c in result.data.clusters]
    order = ["E01", "E02", *(f"E{i:02}" for i in range(50, 2, -1))]
    assert 0 < len(ids) < len(order)
    assert ids == order[: len(ids)]
    assert result.meta.truncation.omitted_items == len(order) - len(ids)
    assert result.meta.truncation.raw_bytes_capped and result.meta.truncation.is_truncated
    assert result.data.level_counts == data.level_counts
    assert data.model_dump_json() == original


@pytest.mark.parametrize("ident", ["worker", "容" * 2000])
def test_extreme_first_sample_still_keeps_evidence(ident: str) -> None:
    data = diagnosis(cluster(1, text="坏\\\n" * 20_000), container=ident)
    result = budget_log_diagnosis(
        data, token_budget=300, runtime_endpoint="unix:///var/run/docker.sock"
    )
    assert_fits(result, 300)
    assert result.data is not None
    (only,) = result.data.clusters
    assert only.cluster_id == "E01"
    assert 0 < len(only.template) <= 120
    assert 0 < len(only.sample) <= 120
    assert only.first_seen == data.clusters[0].first_seen
    assert result.meta.truncation.is_truncated
    assert result.meta.truncation.omitted_items == 0


def test_routine_fallback_prefers_last_activity_and_keeps_counts() -> None:
    routine = [cluster(i, "info") for i in range(1, 6)]
    routine[0].last_seen = "2026-12-08T23:59:59.000Z"
    data = diagnosis(*routine, cluster(6, "debug"))
    result = budget_log_diagnosis(data, token_budget=1200)
    assert result.data is not None
    assert [c.cluster_id for c in result.data.clusters] == ["I01", "I05", "I04"]
    assert result.data.level_counts["info"] == 5
    assert result.meta.next_hint and "min_level='info'" in result.meta.next_hint
    assert not result.meta.truncation.is_truncated
    assert_fits(result, 1200)


def test_debug_only_fallback_and_explicit_error_threshold() -> None:
    data = diagnosis(cluster(1, "debug"))
    result = budget_log_diagnosis(data, token_budget=300)
    assert result.data and result.data.clusters == data.clusters
    assert result.meta.next_hint and "min_level='debug'" in result.meta.next_hint
    assert_fits(result, 300)
    errors = budget_log_diagnosis(data, token_budget=300, min_level="error")
    assert errors.data and errors.data.clusters == []
    assert errors.meta.next_hint is None
    assert_fits(errors, 300)


def test_empty_window_with_long_endpoint() -> None:
    result = budget_log_diagnosis(
        diagnosis(), token_budget=300, runtime_endpoint="ssh://" + "x" * 2000
    )
    assert result.data and result.data.clusters == []
    assert result.meta.truncation.is_truncated
    assert result.meta.runtime_endpoint is None
    assert_fits(result, 300)


@pytest.mark.parametrize("budget", [299, 4001])
def test_unsupported_budgets_fail(budget: int) -> None:
    with pytest.raises(ValueError, match="300 and 4000"):
        budget_log_diagnosis(diagnosis(), token_budget=budget)


def test_many_unique_clusters_probe_only_the_fitting_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sizes: list[int] = []

    def measure(item: ToolEnvelope[LogDiagnosisData]) -> ToolEnvelope[LogDiagnosisData]:
        assert item.data
        sizes.append(len(item.data.clusters))
        return with_token_count(item)

    data = diagnosis(*(cluster(i, text=f"unique-task-{i}") for i in range(1, 2001)))
    # Equal instants keep the input order for this all-singleton fixture.
    for item in data.clusters:
        item.first_seen = item.last_seen = "2026-12-08T12:00:00.000Z"
    monkeypatch.setattr(budgeter, "with_token_count", measure)
    result = budget_log_diagnosis(data, token_budget=1200)
    assert result.data
    count = len(result.data.clusters)
    assert 8 < count < len(data.clusters)
    assert max(sizes) <= 2 * count and count + 1 in sizes
    assert result.data.clusters == data.clusters[:count]
    assert result.meta.truncation.omitted_items == 2000 - count
    assert_fits(result, 1200)
