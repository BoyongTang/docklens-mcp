from datetime import UTC, datetime, timedelta

import pytest

from docklens_mcp.pipeline.parser import parse_events, split_timestamp, utc_millis


def test_timestamp_conversion_and_preserved_indentation() -> None:
    stamp, text = split_timestamp("2026-12-09T01:01:02.345678901+08:00   indented")
    assert stamp == datetime(2026, 12, 8, 17, 1, 2, 345678, tzinfo=UTC)
    assert text == "  indented"
    assert utc_millis(stamp) == "2026-12-08T17:01:02.345Z"
    with pytest.raises(ValueError):
        utc_millis(datetime(2026, 12, 8))


@pytest.mark.parametrize(
    "invalid",
    ["no timestamp", "2026-99-08T10:00:00Z faulty", "0001-01-01T00:00:00+10:00 underflow"],
)
def test_invalid_timestamp_remains_visible(invalid: str) -> None:
    assert split_timestamp(invalid) == (None, invalid)


def test_window_measured_from_previous_physical_line_at_nanosecond_precision() -> None:
    prefix = "2026-12-08T09:00:00."
    events = parse_events(
        [
            prefix + "000000000Z start",
            prefix + "040000000Z   continued",
            prefix + "090000000Z   exactly 50ms",
            prefix + "140000001Z   over 50ms",
            prefix + "260000001Z   120ms later",
        ]
    )
    assert [event.text for event in events] == [
        "start\n  continued\n  exactly 50ms",
        "  over 50ms",
        "  120ms later",
    ]
    assert events[0].first_seen == prefix + "000Z"
    assert events[0].last_seen == prefix + "090Z"


def test_event_limit_fold_and_retained_edge_evidence() -> None:
    # A gapless 151-line incident must split even in the absence of Docker timestamps.
    frames = ["working", *(f"  frame {i}" for i in range(1, 149)), "ValueError: bad input"]
    head, tail = parse_events([*frames, "  overflow"])
    assert head.text.splitlines() == [
        *frames[:3],
        "... [143 intermediate frames folded] ...",
        *frames[-4:],
    ]
    assert head.severity == "error"
    assert head.folded_frames == 143
    assert head.first_seen is None and head.last_seen is None
    assert tail.text == "  overflow"
    assert not tail.folded_frames
    assert len(parse_events(frames[:10])[0].text.splitlines()) == 10
    assert parse_events([]) == []


def test_fold_trace_header_cause_and_tail_without_timestamps() -> None:
    lines = [
        "2026-12-08T12:00:00Z handling request",
        "Traceback (most recent call last):",
        'File "app.py", line 42, in get',
        "    ^^^",
        "Caused by: database layer",
        "at lib.dao(Dao.java:42)",
        "... 4 more",
        "goroutine 20 [running]:",
        "stack backtrace:",
        "app.errors.QueryError: failed",
        "2026-12-08T14:00:00Z \texiting",
    ]
    (event,) = parse_events(lines)
    assert event.first_seen == "2026-12-08T12:00:00.000Z"
    assert event.last_seen == "2026-12-08T14:00:00.000Z"
    assert event.folded_frames == 4
    assert "app.errors.QueryError" in event.text


@pytest.mark.parametrize(
    ("line", "severity"),
    [
        ('{"level":"info","severity":"fatal","msg":"error after retry"}', "info"),
        ('{"level":null,"severity":"n/a","lvl":"TRACE","msg":"error"}', "debug"),
        ('{"severity":"CRITICAL"}', "fatal"),
        ('{"level":"WARNING"}', "warn"),
        ('{"level":"err"}', "error"),
        ('{"msg":"panic"}', "fatal"),
        ("{invalid JSON: warning", "warn"),
        ("TRACE failed to resolve name", "debug"),
        ("errors are counted", "info"),
        ("unhandled java.lang.NullPointerException: request", "error"),
        ("[critical] an error followed by a warning", "fatal"),
        ('{"level":60,"msg":"process crashed"}', "fatal"),
        ('{"level":50,"msg":"db connection refused"}', "error"),
        ('{"level":40,"msg":"slow query"}', "warn"),
        ('{"level":30,"msg":"error handler ready"}', "info"),
        ('{"level":20,"msg":"trace detail"}', "debug"),
        ('{"level":true,"msg":"warning"}', "warn"),
        ('{"level":3,"msg":"ambiguous small ordinal falls back to text"}', "info"),
        ('{"severity":3,"msg":"WARNING low disk"}', "warn"),
        ('{"severity":13,"msg":"backoff"}', "warn"),
        ('{"severity_number":24,"body":"crashed"}', "fatal"),
        ('{"severityNumber":2,"body":"trace"}', "debug"),
        ('{"severityText":"error","level":20,"msg":"timeout"}', "error"),
        ('{"levelno":40,"msg":"failed"}', "error"),
        ('{"level":40,"message":"ERROR cannot read"}', "error"),
        ('{"level":35,"msg":"WARNING quota low"}', "warn"),
        ('{"level":40000,"msg":"ERROR query"}', "error"),
        ('{"severity":"SEVERE","msg":"java jul failure"}', "error"),
        ('{"level":"Information","msg":"dotnet error middleware configured"}', "info"),
        ('{"level":"Verbose","msg":"trace"}', "debug"),
    ],
)
def test_severity(line: str, severity: str) -> None:
    assert parse_events([line])[0].severity == severity


def test_unsorted_event_timestamps_keep_first_and_last_in_time() -> None:
    instant = datetime(2026, 12, 8, tzinfo=UTC)
    later = instant + timedelta(milliseconds=20)
    (event,) = parse_events([utc_millis(later) + " task", utc_millis(instant) + "   frame"])
    assert (event.first_seen, event.last_seen) == (utc_millis(instant), utc_millis(later))


def test_rapid_independent_tracebacks_and_single_line_exceptions_do_not_glue() -> None:
    two_tracebacks = [
        "2026-12-08T10:00:00.000Z Traceback (most recent call last):",
        '2026-12-08T10:00:00.001Z   File "a.py", line 1, in first',
        "2026-12-08T10:00:00.002Z ValueError: one",
        "2026-12-08T10:00:00.010Z Traceback (most recent call last):",
        '2026-12-08T10:00:00.011Z   File "b.py", line 2, in second',
        "2026-12-08T10:00:00.012Z TypeError: two",
    ]
    first, second = parse_events(two_tracebacks)
    assert "ValueError: one" in first.text and "TypeError" not in first.text
    assert "TypeError: two" in second.text and "ValueError" not in second.text

    single_line_burst = [
        f"2026-12-08T10:00:00.{ms:03d}Z ValueError: bad item {ms}" for ms in (0, 10, 20, 30)
    ]
    burst_events = parse_events(single_line_burst)
    assert len(burst_events) == 4

    # Real Python chained tracebacks have blank lines both before and after the bridge line.
    chained = [
        "2026-12-08T10:00:00.000Z Traceback (most recent call last):",
        '2026-12-08T10:00:00.001Z   File "a.py", line 1, in first',
        "2026-12-08T10:00:00.002Z KeyError: 'missing'",
        "2026-12-08T10:00:00.003Z ",
        (
            "2026-12-08T10:00:00.004Z "
            "During handling of the above exception, another exception occurred:"
        ),
        "2026-12-08T10:00:00.005Z ",
        "2026-12-08T10:00:00.006Z Traceback (most recent call last):",
        '2026-12-08T10:00:00.007Z   File "b.py", line 2, in second',
        "2026-12-08T10:00:00.008Z RuntimeError: wrapper failed",
    ]
    (merged,) = parse_events(chained)
    assert "KeyError" in merged.text and "RuntimeError: wrapper failed" in merged.text
    # A trailing blank line after a standalone traceback is NOT glued into the traceback.
    tb_then_blank = [*chained[:4], "2026-12-08T10:00:00.005Z INFO next"]
    assert [e.severity for e in parse_events(tb_then_blank)] == ["error", "info", "info"]
    assert len(parse_events(chained[:4])) == 2
