from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, call, create_autospec, patch

import pytest

from docklens_mcp.analyzers.logs import diagnose_logs, fetch_log_slice
from docklens_mcp.config import Settings
from docklens_mcp.pipeline.budgeter import estimate_tokens
from docklens_mcp.runtime.facade import ReadOnlyDockerFacade
from docklens_mcp.schemas import UNTRUSTED_DATA_NOTICE, InvalidArgument, LogSliceLine


@pytest.fixture
def facade() -> Mock:
    fake: Mock = create_autospec(ReadOnlyDockerFacade, instance=True, spec_set=True)
    fake.runtime_endpoint = "unix:///tmp/docklens-engine.sock"
    return fake


@pytest.mark.parametrize("language", ["en", "zh"])
@pytest.mark.parametrize(
    "header",
    [
        'Cookie: a=b; token="canary-marker"',
        'Set-Cookie: a=b; Expires=Wed, 09 Jun 2027 10:18:14 GMT; Secure, sid="canary-marker"',
    ],
)
def test_quoted_cookie_is_private_in_both_tools_and_search(
    facade: Mock, language: str, header: str
) -> None:
    settings = Settings(language=language)
    facade.fetch_logs_raw.return_value = (
        f"2026-12-26T06:00:00Z ERROR {header} status=403\n".encode(),
        False,
    )
    for report in (
        diagnose_logs(facade, settings, "api"),
        fetch_log_slice(facade, settings, "api"),
    ):
        wire = report.model_dump_json()
        assert report.ok and "status=403" in wire and "[REDACTED]" in wire
        assert "canary-marker" not in wire
    search = fetch_log_slice(facade, settings, "api", keyword="canary-marker")
    assert search.data and not search.data.anchor_matched


def test_otel_errors_survive_error_threshold(facade: Mock) -> None:
    facade.fetch_logs_raw.return_value = (
        b'{"severity":17,"msg":"ERROR connection refused"}\n'
        b'{"severityNumber":20,"body":"timeout"}\n'
        b'{"level":50,"msg":"pool empty"}\n',
        False,
    )
    result = diagnose_logs(facade, Settings(), "api", min_level="error")
    assert result.data and result.data.level_counts["error"] == 3
    assert len(result.data.clusters) == 3


def test_cluster_first_seen_opens_redacted_context(facade: Mock) -> None:
    facade.fetch_logs_raw.return_value = (
        b"2026-12-08T01:00:00Z INFO worker ready\n"
        b"2026-12-08T01:00:01.123456789Z ERROR MemoryError token=context-canary\n"
        b"2026-12-08T01:00:02Z ERROR MemoryError token=context-canary\n",
        False,
    )
    settings = Settings()
    diagnosis = diagnose_logs(facade, settings, "worker")
    assert diagnosis.data
    (cluster,) = diagnosis.data.clusters
    assert cluster.count == 2 and cluster.first_seen
    window = fetch_log_slice(
        facade,
        settings,
        "worker",
        around_timestamp=cluster.first_seen,
        before_lines=1,
        after_lines=1,
    )
    assert window.data and window.data.anchor_matched
    before, anchor, after = window.data.lines
    assert "worker ready" in before.content
    assert anchor.is_anchor and anchor.timestamp == cluster.first_seen
    assert "MemoryError" in anchor.content and "[REDACTED]" in anchor.content
    assert not after.is_anchor and "context-canary" not in window.model_dump_json()


def test_diagnosis_full_pipeline_at_default_budget(facade: Mock) -> None:
    facade.fetch_logs_raw.return_value = (
        b"2026-12-08T01:00:00Z INFO waiting 10%\rINFO started\r\n"
        b"2026-12-08T01:00:01.000000001Z ERROR CacheError: remote=10.1.1.1 project_key=canary\n"
        b"2026-12-08T01:00:02Z ERROR CacheError: remote=10.1.2.1 project_key=canary\n"
        b"2026-12-08T01:00:02.020Z  at worker(\xff)\n",
        True,
    )
    settings = Settings(default_token_budget=800, extra_redact_keys=("project_key",))
    start = datetime.now(UTC) - timedelta(minutes=15)
    result = diagnose_logs(facade, settings, "api")
    end = datetime.now(UTC) - timedelta(minutes=15)
    args, kw = facade.fetch_logs_raw.call_args
    assert args == ("api",) and start <= kw["since"] <= end
    assert kw["max_bytes"] == settings.max_raw_log_bytes and kw["tail"] == 2000
    assert result.data and result.data.scanned_lines == 4 and result.data.parsed_events == 3
    assert result.data.level_counts == {"error": 2, "info": 1, "debug": 0, "fatal": 0, "warn": 0}
    assert result.data.time_range == ("2026-12-08T01:00:00.000Z", "2026-12-08T01:00:02.020Z")
    assert result.meta.token_budget == 800
    assert result.meta.truncation.raw_bytes_capped
    wire = result.model_dump_json()
    assert "canary" not in wire and "[REDACTED]" in wire and "�" in wire
    assert result.meta.estimated_tokens == estimate_tokens(wire) <= 800


def test_absolute_since_and_empty_bytes(facade: Mock) -> None:
    facade.fetch_logs_raw.return_value = (b"", False)
    result = diagnose_logs(facade, Settings(), "api", since="2026-12-08T12:34:56.123456789+08:00")
    assert facade.fetch_logs_raw.call_args.kwargs["since"] == datetime(
        2026, 12, 8, 4, 34, 56, 123456, tzinfo=UTC
    )
    assert result.data and result.data.time_range == (None, None) and result.data.scanned_lines == 0
    assert not result.data.clusters and not result.meta.truncation.is_truncated


@pytest.mark.parametrize(
    "since",
    [
        "15min",
        "0h",
        "2026-12-08",
        "9" * 5000 + "d",
        "2026-02-30T00:00:00Z",
        "2026-12-08T00:00:00Z junk",
    ],
)
def test_invalid_since_before_fetch(facade: Mock, since: str) -> None:
    with pytest.raises(InvalidArgument, match="15m"):
        diagnose_logs(facade, Settings(), "api", since=since)
    facade.fetch_logs_raw.assert_not_called()


def test_invalid_numeric_arguments_before_fetch(facade: Mock) -> None:
    with pytest.raises(InvalidArgument, match="tail_scan_limit"):
        diagnose_logs(facade, Settings(), "api", tail_scan_limit=10)
    with pytest.raises(InvalidArgument, match="token_budget"):
        diagnose_logs(facade, Settings(), "api", token_budget=0)
    with pytest.raises(InvalidArgument, match="before_lines"):
        fetch_log_slice(facade, Settings(), "api", before_lines=-1)
    with pytest.raises(InvalidArgument, match="RFC3339"):
        fetch_log_slice(facade, Settings(), "api", around_timestamp="yesterday")
    with pytest.raises(InvalidArgument, match="datetime range"):
        fetch_log_slice(facade, Settings(), "api", around_timestamp="0001-01-01T00:00:01Z")
    facade.fetch_logs_raw.assert_not_called()


def test_timestamp_expand_once_and_precise_nanosecond_lower_bound(facade: Mock) -> None:
    settings = Settings()
    anchor = datetime(2026, 12, 8, 0, 0, tzinfo=UTC)
    raw = (
        b"2026-12-08T00:00:00.000000001Z first\n"
        b"2026-12-08T00:00:00.000000003Z target\n"
        b"2026-12-08T00:00:02Z last"
    )
    facade.fetch_logs_raw.side_effect = [(b"", False), (raw, True)]
    result = fetch_log_slice(
        facade, settings, "api", "2026-12-08T00:00:00.000000002Z", before_lines=1, after_lines=0
    )
    assert facade.fetch_logs_raw.call_args_list == [
        call(
            "api",
            since=anchor - timedelta(seconds=r),
            until=anchor + timedelta(seconds=r),
            tail=5000,
            max_bytes=settings.max_raw_log_bytes,
        )
        for r in (60, 300)
    ]
    assert result.data and result.data.window_scanned_lines == 3
    assert result.data.anchor_matched and result.data.mode == "around_timestamp"
    assert [(line.line_no, line.is_anchor) for line in result.data.lines] == [(1, False), (2, True)]
    assert (
        result.meta.truncation.raw_bytes_capped
        and result.meta.untrusted_data_notice == UNTRUSTED_DATA_NOTICE
    )


def test_timestamp_keyword_neighborhood_and_physical_order(facade: Mock) -> None:
    facade.fetch_logs_raw.return_value = (
        b"2026-12-08T00:00:06Z hit\nno timestamp\n"
        b"2026-12-08T00:00:08Z hit (earlier tied neighbor)\n2026-12-08T00:00:07Z anchor\n"
        b"2026-12-08T00:00:09Z hit (later tied neighbor)\n",
        False,
    )
    result = fetch_log_slice(facade, Settings(), "api", "2026-12-08T00:00:07Z", "HIT", 1, 1)
    assert result.data and result.data.anchor_matched
    assert [(line.line_no, line.timestamp, line.is_anchor) for line in result.data.lines] == [
        (2, None, False),
        (3, "2026-12-08T00:00:08.000Z", True),
        (4, "2026-12-08T00:00:07.000Z", False),
    ]
    latest = fetch_log_slice(facade, Settings(), "api", "2026-12-08T00:00:12Z", "absent", 0, 0)
    assert latest.data and latest.data.lines[0].line_no == 5


@pytest.mark.parametrize("raw", [b"", b"no timestamp\n"])
def test_no_timestamp_match(facade: Mock, raw: bytes) -> None:
    facade.fetch_logs_raw.return_value = (raw, False)
    result = fetch_log_slice(facade, Settings(), "api", "2026-12-08T00:00:12Z")
    assert result.data and not result.data.anchor_matched and not result.data.lines
    assert result.meta.next_hint and "timestamp" in result.meta.next_hint
    assert facade.fetch_logs_raw.call_count == (1 if raw else 2)


def test_keyword_latest_literal_hit_and_miss(facade: Mock) -> None:
    facade.fetch_logs_raw.return_value = (
        b"WARN [sync]\nready\nWARN [SYNC] token=canary\r\n\n",
        False,
    )
    settings = Settings()
    result = fetch_log_slice(
        facade, settings, "api", keyword="[sync]", before_lines=0, after_lines=1
    )
    facade.fetch_logs_raw.assert_called_once_with(
        "api", tail=5000, max_bytes=settings.max_raw_log_bytes
    )
    assert result.data and result.data.mode == "keyword" and result.data.window_scanned_lines == 4
    assert [(line.line_no, line.is_anchor, line.content) for line in result.data.lines] == [
        (3, True, "WARN [SYNC] token=[REDACTED]"),
        (4, False, ""),
    ]
    miss = fetch_log_slice(facade, settings, "api", keyword="[missing]")
    assert miss.data and not miss.data.anchor_matched and not miss.data.lines
    assert miss.meta.next_hint and "5,000" in miss.meta.next_hint


def test_tail_minimum_and_latest_evidence_on_overflow(facade: Mock) -> None:
    facade.fetch_logs_raw.return_value = (b"plain\rfinal", False)
    result = fetch_log_slice(facade, Settings(), "api", before_lines=0, after_lines=0)
    assert result.data and result.data.lines[0].content == "final"
    assert facade.fetch_logs_raw.call_args.kwargs["tail"] == 1
    assert result.data.mode == "tail" and not result.data.anchor_matched
    facade.fetch_logs_raw.return_value = (("字" * 800 + "\n").encode() * 200, False)
    result = fetch_log_slice(facade, Settings(), "api", before_lines=100, after_lines=100)
    assert facade.fetch_logs_raw.call_args.kwargs["tail"] == 200
    assert result.data and [line.line_no for line in result.data.lines] == [200]
    assert result.meta.truncation.omitted_items == 199
    assert result.meta.estimated_tokens == estimate_tokens(result.model_dump_json()) <= 1600


def test_budget_preserves_anchor_and_balanced_context(facade: Mock) -> None:
    lines = [f"{i} " + "line " * 140 for i in range(100)]
    lines[50] += "ANCHOR"
    facade.fetch_logs_raw.return_value = ("\n".join(lines).encode(), False)
    result = fetch_log_slice(
        facade, Settings(), "api", keyword="anchor", before_lines=40, after_lines=40
    )
    assert result.data and result.meta.truncation.is_truncated
    selected = result.data.lines
    assert len(selected) > 2 and [line.line_no for line in selected if line.is_anchor] == [51]
    assert abs((51 - selected[0].line_no) - (selected[-1].line_no - 51)) <= 1
    assert len(selected) + result.meta.truncation.omitted_items == 81
    assert result.meta.estimated_tokens == estimate_tokens(result.model_dump_json()) <= 1600


def test_extreme_endpoint_and_container_cannot_displace_anchor(facade: Mock) -> None:
    facade.runtime_endpoint = "unix:///" + "x" * 20_000
    facade.fetch_logs_raw.return_value = (("match " + "坏" * 900).encode(), False)
    result = fetch_log_slice(facade, Settings(), "容" * 900, keyword="match")
    assert result.data and result.data.lines[0].is_anchor
    assert result.meta.truncation.is_truncated and result.meta.runtime_endpoint is None
    assert result.meta.estimated_tokens == estimate_tokens(result.model_dump_json()) <= 1600


def test_json_escaped_control_characters_cannot_displace_anchor(facade: Mock) -> None:
    facade.fetch_logs_raw.return_value = (b"match " + b"\x00" * 990, False)
    result = fetch_log_slice(facade, Settings(), "api", keyword="match")
    assert result.data and result.data.lines[0].is_anchor
    assert result.data.lines[0].content.startswith("match ")
    assert result.meta.truncation.is_truncated and result.meta.truncation.omitted_items == 0
    assert result.meta.estimated_tokens == estimate_tokens(result.model_dump_json()) <= 1600
    # Endpoint credentials on custom facades are sanitized in log tools too.
    facade.runtime_endpoint = "tcp://admin:secret-pass@127.0.0.1:2375"
    facade.fetch_logs_raw.return_value = (b"2026-12-08T00:00:00Z ERROR boom\n", False)
    for out in (
        diagnose_logs(facade, Settings(), "api"),
        fetch_log_slice(facade, Settings(), "api"),
    ):
        assert "secret-pass" not in out.model_dump_json()


@pytest.mark.parametrize("clipped", [False, True])
def test_complete_or_clipped_pem_is_hidden_in_both_tools(facade: Mock, clipped: bool) -> None:
    prefix = "2026-12-08T10:00:00.123456789Z "
    body = "abcDEF123+/x" * 5 + "abcd"
    token = "ASIA" + "9876DEMO5678TEST"
    lines = [body, "VGVzdA==", "-----END PRIVATE KEY-----", f"ERROR test failure ({token})"]
    if not clipped:
        lines.insert(0, "ERROR loading -----BEGIN PRIVATE KEY-----")
    raw = "".join(prefix + line + "\n" for line in lines).encode()
    facade.fetch_logs_raw.return_value = (raw, clipped)
    settings = Settings()
    diagnosis = diagnose_logs(facade, settings, "api", min_level="info")
    sliced = fetch_log_slice(facade, settings, "api", keyword="test failure")
    for wire in (diagnosis.model_dump_json(), sliced.model_dump_json()):
        assert "[REDACTED_PRIVATE_KEY]" in wire and "[REDACTED_KEY]" in wire
        assert all(secret not in wire for secret in [body, "VGVzdA==", token])
    assert sliced.data and sliced.data.lines[-1].is_anchor
    assert all(line.timestamp == "2026-12-08T10:00:00.123Z" for line in sliced.data.lines)
    hidden = fetch_log_slice(facade, settings, "api", keyword=body)
    assert hidden.data and not hidden.data.anchor_matched and hidden.data.lines == []


def test_first_and_latest_search_the_same_bounded_keyword_window(facade: Mock) -> None:
    raw = (
        b"2026-12-08T10:00:00.000000001Z stale MATCH\n"
        b"missing timestamp MATCH\n"
        b"2026-12-08T10:00:00.000000002Z first match\n"
        b"2026-12-08T10:00:00.000000003Z second MATCH\n"
    )
    facade.fetch_logs_raw.return_value = (raw, False)
    lower = "2026-12-08T10:00:00.000000002Z"
    for occurrence in ("first", "latest"):
        result = fetch_log_slice(
            facade,
            Settings(),
            "api",
            keyword="mAtCh",
            since=lower,
            occurrence=occurrence,
            before_lines=0,
            after_lines=0,
        )
        assert result.data and result.data.window_scanned_lines == 2
        assert [line.content for line in result.data.lines if line.is_anchor] == [
            "first match" if occurrence == "first" else "second MATCH"
        ]
        assert facade.fetch_logs_raw.call_args.kwargs["since"] == datetime(
            2026, 12, 8, 10, tzinfo=UTC
        )
        assert facade.fetch_logs_raw.call_args.kwargs["tail"] == 5000
    result = fetch_log_slice(facade, Settings(), "api", since=lower)
    assert result.data and [line.content for line in result.data.lines] == [
        "first match",
        "second MATCH",
    ]
    facade.fetch_logs_raw.return_value = (
        b"outside MATCH\n" + b"ready\n" * 4999 + b"inside MATCH\n",
        False,
    )
    result = fetch_log_slice(
        facade, Settings(), "api", keyword="MATCH", occurrence="first", before_lines=0
    )
    assert result.data and result.data.window_scanned_lines == 5000
    assert [line.content for line in result.data.lines] == ["inside MATCH"]


def test_slice_relative_since_and_invalid_since(facade: Mock) -> None:
    facade.fetch_logs_raw.return_value = (b"", False)
    before = datetime.now(UTC) - timedelta(hours=2)
    fetch_log_slice(facade, Settings(), "api", keyword="event", since="2h", occurrence="first")
    after = datetime.now(UTC) - timedelta(hours=2)
    assert before <= facade.fetch_logs_raw.call_args.kwargs["since"] <= after
    facade.fetch_logs_raw.reset_mock()
    with pytest.raises(InvalidArgument, match="15m"):
        fetch_log_slice(facade, Settings(), "api", since="nonsense")
    facade.fetch_logs_raw.assert_not_called()


def test_timestamp_search_intersects_since_and_never_queries_an_inverted_range(
    facade: Mock,
) -> None:
    anchor = "2026-12-08T10:00:00Z"
    facade.fetch_logs_raw.return_value = (
        b"2026-12-08T10:01:29.999999999Z hidden\n2026-12-08T10:01:30Z visible\n",
        False,
    )
    result = fetch_log_slice(facade, Settings(), "api", anchor, since="2026-12-08T10:01:30Z")
    assert result.data and [line.content for line in result.data.lines] == ["visible"]
    facade.fetch_logs_raw.assert_called_once_with(
        "api",
        since=datetime(2026, 12, 8, 10, 1, 30, tzinfo=UTC),
        until=datetime(2026, 12, 8, 10, 5, tzinfo=UTC),
        tail=5000,
        max_bytes=Settings().max_raw_log_bytes,
    )
    facade.fetch_logs_raw.reset_mock()
    result = fetch_log_slice(facade, Settings(), "api", anchor, since="2026-12-08T10:10:00Z")
    assert result.data and not result.data.anchor_matched and not result.data.lines
    facade.fetch_logs_raw.assert_not_called()


@pytest.mark.parametrize(
    ("raw", "clusters", "hinted"),
    [
        (b"2026-12-08T00:00:01Z INFO ready\n2026-12-08T00:00:02Z DEBUG poll\n", True, True),
        (b"2026-12-08T00:00:01Z ERROR boom\n", True, False),
        (b"", False, False),
    ],
)
def test_routine_fallback_only_for_nonempty_info_or_debug_window(
    facade: Mock, raw: bytes, clusters: bool, hinted: bool
) -> None:
    facade.fetch_logs_raw.return_value = (raw, False)
    result = diagnose_logs(facade, Settings(), "api")
    assert result.data and bool(result.data.clusters) is clusters
    assert (result.meta.next_hint is not None) is hinted


def test_diagnosis_since_keeps_whole_second_precision(facade: Mock) -> None:
    facade.fetch_logs_raw.return_value = (b"2026-12-08T00:00:00.100Z ERROR early\n", False)
    result = diagnose_logs(facade, Settings(), "api", since="2026-12-08T00:00:00.900Z")
    assert result.data and result.data.scanned_lines == 1 and result.data.clusters
    assert facade.fetch_logs_raw.call_args.kwargs["since"] == datetime(
        2026, 12, 8, microsecond=900000, tzinfo=UTC
    )


def test_timestamp_anchor_survives_an_absent_keyword(facade: Mock) -> None:
    facade.fetch_logs_raw.return_value = (
        b"2026-12-08T00:00:01Z one\n2026-12-08T00:00:02Z two\n2026-12-08T00:00:03Z three\n",
        False,
    )
    result = fetch_log_slice(facade, Settings(), "api", "2026-12-08T00:00:02Z", "absent", 0, 0)
    assert result.data and result.data.anchor_matched and result.data.mode == "around_timestamp"
    assert [(line.content, line.is_anchor) for line in result.data.lines] == [("two", True)]


@pytest.mark.parametrize("ending", [b"", b"\n", b"\r\n"])
def test_scan_limit_holds_when_the_driver_returns_extra_lines(facade: Mock, ending: bytes) -> None:
    raw = b"ERROR outside window\n" + b"INFO ready\r\n" * 99 + b"old\rINFO last" + ending
    facade.fetch_logs_raw.return_value = (raw, False)
    result = diagnose_logs(facade, Settings(), "api", tail_scan_limit=100)
    assert result.data and result.data.scanned_lines == result.data.parsed_events == 100
    assert result.data.level_counts["info"] == 100
    assert result.data.level_counts["error"] == 0
    assert "outside" not in result.model_dump_json()
    assert result.meta.next_hint
    tail = fetch_log_slice(facade, Settings(), "api", before_lines=0, after_lines=0)
    assert tail.data and [line.content for line in tail.data.lines] == ["INFO last"]


def test_line_shortening_is_distinct_from_byte_cap_or_omitted_rows(facade: Mock) -> None:
    raw = b"2026-12-08T00:00:00Z ERROR " + b"a" * 600 + b"needle" + b"b" * 600 + b"\n"
    facade.fetch_logs_raw.return_value = (raw, False)
    tail = fetch_log_slice(facade, Settings(), "api")
    assert tail.data and "chars truncated" in tail.data.lines[0].content
    miss = fetch_log_slice(facade, Settings(), "api", keyword="needle")
    assert miss.data and not miss.data.anchor_matched
    for reply in (tail, miss, diagnose_logs(facade, Settings(), "api")):
        assert reply.meta.truncation.is_truncated
        assert not reply.meta.truncation.raw_bytes_capped
        assert reply.meta.truncation.omitted_items == 0
        assert reply.meta.estimated_tokens == estimate_tokens(reply.model_dump_json())

    # The literal marker, redaction and a row excluded by since do not imply truncation.
    facade.fetch_logs_raw.return_value = (
        raw + b"2026-12-08T00:00:01Z ... [900 chars truncated] ... token=canary\n",
        False,
    )
    kept = fetch_log_slice(facade, Settings(), "api", since="2026-12-08T00:00:01Z")
    assert kept.data and kept.data.window_scanned_lines == 1
    assert "canary" not in kept.model_dump_json() and not kept.meta.truncation.is_truncated


def test_empty_tail_and_blank_records_are_distinct(facade: Mock) -> None:
    for raw, expected in [(b"", []), (b"\n", [""]), (b"hello\r\n\n", ["hello", ""])]:
        facade.fetch_logs_raw.return_value = (raw, False)
        result = fetch_log_slice(facade, Settings(), "api")
        assert result.data and result.data.window_scanned_lines == len(expected)
        assert [line.content for line in result.data.lines] == expected


def test_keyword_search_materializes_only_the_selected_context(facade: Mock) -> None:
    facade.fetch_logs_raw.return_value = (
        b"2026-12-08T00:00:00Z INFO ready\n" * 4999
        + b"2026-12-08T00:00:01Z ERROR target token=canary\n",
        False,
    )
    with patch("docklens_mcp.analyzers.logs.LogSliceLine", wraps=LogSliceLine) as make_line:
        for needle in ("2026-12-08", "canary"):
            miss = fetch_log_slice(facade, Settings(), "api", keyword=needle)
            assert miss.data and not miss.data.lines and miss.data.window_scanned_lines == 5000
        make_line.assert_not_called()
        hit = fetch_log_slice(
            facade, Settings(), "api", keyword="target", before_lines=0, after_lines=0
        )
        assert hit.data and hit.data.lines[0].line_no == 5000
        assert hit.data.lines[0].content == "ERROR target token=[REDACTED]"
        make_line.assert_called_once()


@pytest.mark.parametrize(
    ("instant", "line_no"),
    [("00.000000001", 2), ("01.000000001", 1), ("02.000000002", 4)],
)
def test_duplicate_nanoseconds_and_interleaved_streams(
    facade: Mock, instant: str, line_no: int
) -> None:
    facade.fetch_logs_raw.return_value = (
        b"2026-12-08T00:00:02.000000001Z second\n"
        b"2026-12-08T00:00:01Z first\n"
        b"2026-12-08T00:00:01Z first duplicate\n"
        b"2026-12-08T00:00:02.000000001Z second duplicate\n",
        False,
    )
    result = fetch_log_slice(
        facade, Settings(), "api", f"2026-12-08T00:00:{instant}Z", before_lines=0, after_lines=0
    )
    assert result.data and [row.line_no for row in result.data.lines] == [line_no]
