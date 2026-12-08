import math
from collections import Counter
from pathlib import Path

import pytest

from docklens_mcp.pipeline.budgeter import budget_log_diagnosis
from docklens_mcp.pipeline.clusterer import cluster_events, normalize_template
from docklens_mcp.pipeline.parser import LogEvent, parse_events
from docklens_mcp.pipeline.sanitizer import sanitize_line
from docklens_mcp.schemas import LogDiagnosisData, ToolEnvelope


def test_high_frequency_retries_group_despite_dynamic_fields() -> None:
    lines = [
        f"2026-12-08T12:30:{n:02}Z ERROR connect 10.1.2.{n}:5432 "
        f"id=130b0962-b6cd-4eba-87cc-{n:012x} pointer=0x{n:x} took {n + 2}.25ms"
        for n in range(30)
    ]
    (cluster,) = cluster_events(parse_events(lines))
    assert cluster.cluster_id == "E01"
    assert cluster.count == 30
    assert cluster.first_seen == "2026-12-08T12:30:00.000Z"
    assert cluster.last_seen == "2026-12-08T12:30:29.000Z"
    assert cluster.sample == lines[0].split(" ", 1)[1]
    assert cluster.template == "ERROR connect {IP} id={UUID} pointer={HEX} took {NUM}"


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        ("time=2026-12-08T01:02:03.987654321+08:00", "time={TS}"),
        ("when=2026-12-08 01:02:03", "when={TS}"),
        ("ip=2001:db8:aa::13", "ip={IP}"),
        ("ip=[2001:db8::1]:8090", "ip={IP}"),
        ("peer ::ffff:192.0.2.128.", "peer {IP}."),
        ("hosts 127.0.0.1, ::, ::1 and [::1]", "hosts {IP}, {IP}, {IP} and {IP}"),
        ("bad 1.2.3.4:abc", "bad {NUM}.{NUM}:abc"),
        ("phase v42 0000ABCD abcd5678 0XF0", "phase v42 {HEX} {HEX} {HEX}"),
        ("lag=142ms cpu 12.5% rss 31MiB", "lag={NUM} cpu {NUM} rss {NUM}"),
        ("version 1.2.3", "version {NUM}.{NUM}"),
        ("[bad::face::ab]", "[bad::face::ab]"),
    ],
)
def test_mask_order_and_boundaries(sample: str, expected: str) -> None:
    assert normalize_template(sample) == expected


def test_truncation_does_not_change_cluster_identity_or_numbering() -> None:
    prefix = "a" * 600
    events = [
        LogEvent(None, None, "error", prefix + " crashed", 12),
        LogEvent(None, None, "error", prefix + " failed"),
        LogEvent(None, None, "warn", prefix + " failed"),
    ]
    clusters = cluster_events(events)
    assert [c.cluster_id for c in clusters] == ["E01", "E02", "W01"]
    assert all(c.template == prefix[:300] and c.sample == prefix[:500] for c in clusters)
    assert clusters[0].folded_frames == 12
    assert cluster_events([]) == []


def test_ranges_from_unsorted_and_undated_repeats_and_first_sample() -> None:
    lines = [
        "WARN retry 9",
        "2026-12-08T20:30:02Z WARN retry 10",
        "2026-12-08T20:30:00Z WARN retry 2",
        "WARN retry 33",
        "2026-12-08T20:30:03Z WARN retry 3",
    ]
    (cluster,) = cluster_events(parse_events(lines))
    assert cluster.count == 5
    assert cluster.first_seen == "2026-12-08T20:30:00.000Z"
    assert cluster.last_seen == "2026-12-08T20:30:03.000Z"
    assert cluster.sample == lines[0]


@pytest.mark.parametrize("budget", [300, 1200])
def test_crash_loop_end_to_end(budget: int) -> None:
    raw = (Path(__file__).parent / "fixtures" / "python_crash_loop.log").read_text("utf-8")
    secret = "fixture-db-demo-only"
    assert raw.count(secret) == 200
    lines = raw.splitlines()
    assert len(lines) == 2000
    events = parse_events(sanitize_line(line) for line in lines)
    counts = Counter(event.severity for event in events)
    assert counts == {"error": 200, "warn": 200, "info": 200, "debug": 200}
    data = LogDiagnosisData(
        container="worker",
        scanned_lines=len(lines),
        parsed_events=len(events),
        time_range=(events[0].first_seen, events[-1].last_seen),
        level_counts=dict(counts),
        clusters=cluster_events(events),
    )

    result = budget_log_diagnosis(data, token_budget=budget, min_level="info")
    wire = result.model_dump_json()
    assert secret not in wire
    restored = ToolEnvelope[LogDiagnosisData].model_validate_json(wire)
    assert restored.ok and restored.data
    primary = restored.data.clusters[0]
    assert primary.count == 200 and primary.severity == "error"
    assert primary.first_seen == "2026-12-08T10:00:00.000Z"
    assert "MemoryError" in primary.sample
    ascii_chars = sum(ord(ch) < 128 for ch in wire)
    measured = math.ceil(ascii_chars / 3.5 + (len(wire) - ascii_chars) * 1.2)
    assert measured == restored.meta.estimated_tokens <= budget
    if budget == 1200:
        # The credential-bearing event must survive filtering to exercise redaction.
        (routine,) = (cluster for cluster in restored.data.clusters if cluster.severity == "info")
        assert "postgresql://worker:[REDACTED]@db:5432/jobs" in routine.sample
