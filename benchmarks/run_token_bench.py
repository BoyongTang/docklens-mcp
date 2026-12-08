"""Benchmark two exact fixture documents against the production analyzers offline."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from unittest.mock import create_autospec

from docklens_mcp.analyzers.fault import inspect_container_fault
from docklens_mcp.analyzers.logs import diagnose_logs
from docklens_mcp.config import Settings
from docklens_mcp.pipeline.budgeter import estimate_tokens
from docklens_mcp.runtime.facade import ReadOnlyDockerFacade
from docklens_mcp.schemas import ContainerFaultData, LogDiagnosisData, ToolEnvelope

_FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
_CANARY = "fixture-db-demo-only"
_LINES = 2000
_BUDGET = 1200
_RUNS = 7
Documents = tuple[str, str]


def measured(operation: Callable[[], Documents]) -> tuple[Documents, float]:
    expected = operation()  # warm both paths before measuring
    elapsed = []
    for _ in range(_RUNS):
        start = perf_counter_ns()
        docs = operation()
        elapsed.append((perf_counter_ns() - start) / 1_000_000)
        if docs != expected:
            raise RuntimeError("Fixture processing produced non-deterministic documents")
    return expected, median(elapsed)


def reduction(native: int, packed: int) -> str:
    return f"{100 * (native - packed) / native:.2f}%"


def main() -> None:
    inspect_raw = (_FIXTURES / "inspect_oom_container.json").read_bytes()
    logs_raw = (_FIXTURES / "python_crash_loop.log").read_bytes()
    native, native_ms = measured(lambda: (inspect_raw.decode("utf-8"), logs_raw.decode("utf-8")))
    inspect = json.loads(native[0])
    lines = native[1].splitlines()
    assert len(lines) == _LINES, "Benchmark requires exactly 2,000 physical lines"
    target = inspect["Name"].removeprefix("/")
    since = lines[0].split(maxsplit=1)[0]
    settings = Settings(default_token_budget=_BUDGET)
    facade = create_autospec(ReadOnlyDockerFacade, instance=True, spec_set=True)
    facade.runtime_endpoint = "unix:///fixture/docker.sock"
    facade.inspect_container_raw.return_value = inspect
    facade.fetch_logs_raw.return_value = (logs_raw, False)

    def analyze() -> Documents:
        fault = inspect_container_fault(facade, settings, target)
        logs = diagnose_logs(facade, settings, target, since=since, token_budget=_BUDGET)
        return fault.model_dump_json(), logs.model_dump_json()

    packed, packed_ms = measured(analyze)
    facade.fetch_logs_raw.assert_called_with(
        target,
        since=datetime.fromisoformat(since),
        tail=_LINES,
        max_bytes=settings.max_raw_log_bytes,
    )
    facade.inspect_container_raw.assert_called_with(target)
    fault = ToolEnvelope[ContainerFaultData].model_validate_json(packed[0])
    logs = ToolEnvelope[LogDiagnosisData].model_validate_json(packed[1])
    assert fault.ok and fault.data and logs.ok and logs.data
    assert logs.data.scanned_lines == _LINES and not logs.meta.truncation.raw_bytes_capped
    for text, meta in ((packed[0], fault.meta), (packed[1], logs.meta)):
        assert estimate_tokens(text) == meta.estimated_tokens <= _BUDGET == meta.token_budget

    raw_state = inspect["State"]
    assert raw_state["ExitCode"] == fault.data.exit_code == 137
    assert raw_state["OOMKilled"] is True and fault.data.oom_killed
    # Compute the source feature independently of the parser used by the analyzers.
    first_error = next(line for line in lines if re.search(r"\bERROR\s+MemoryError:", line))
    error_time, error_text = first_error.split(maxsplit=1)
    exception = error_text.split()[1].removesuffix(":")
    first_utc = (
        datetime.fromisoformat(error_time).astimezone(UTC).isoformat(timespec="milliseconds")
    )
    first_utc = first_utc.replace("+00:00", "Z")
    first_cluster = next(
        (c for c in logs.data.clusters if c.severity == "error" and c.first_seen == first_utc), None
    )
    assert first_cluster is not None, "Serialized diagnosis lost the first error's timestamp"
    match = re.search(r"\bERROR\s+([\w.]+):", first_cluster.sample)
    assert match and match[1] == exception, "Serialized diagnosis lost the first exception class"

    raw_hits = sum(text.count(_CANARY) for text in native)
    packed_hits = sum(text.count(_CANARY) for text in packed)
    assert all(_CANARY in text for text in native), "Both source documents need a positive control"
    assert packed_hits == 0, "A fixture credential survived in a serialized response"
    raw_bytes = len(inspect_raw) + len(logs_raw)
    packed_bytes = sum(len(text.encode("utf-8")) for text in packed)
    raw_tokens, packed_tokens = (sum(map(estimate_tokens, docs)) for docs in (native, packed))
    assert raw_bytes > packed_bytes and raw_tokens > packed_tokens

    sys.stdout.write(
        "| Metric | Native fixture output | docklens-mcp | Reduction |\n"
        "| --- | ---: | ---: | ---: |\n"
        f"| UTF-8 bytes | {raw_bytes:,} | {packed_bytes:,} | "
        f"{reduction(raw_bytes, packed_bytes)} |\n"
        f"| Estimated tokens | {raw_tokens:,} | {packed_tokens:,} | "
        f"{reduction(raw_tokens, packed_tokens)} |\n"
        f"| Local processing, median of {_RUNS} runs (ms) | "
        f"{native_ms:.3f} | {packed_ms:.3f} | — |\n"
        f"| Plaintext fixture credential occurrences | {raw_hits} | {packed_hits} | — |\n"
        f"| Exit code | {raw_state['ExitCode']} | {fault.data.exit_code} | — |\n"
        f"| Killed by OOM | {str(raw_state['OOMKilled']).lower()} | "
        f"{str(fault.data.oom_killed).lower()} | — |\n"
        f"| First exception class | `{exception}` | `{match[1]}` | — |\n"
        f"| First error time (UTC) | `{first_utc}` | `{first_cluster.first_seen}` | — |\n"
    )


if __name__ == "__main__":
    main()
