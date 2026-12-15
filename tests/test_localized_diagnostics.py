"""Localized response text participates in the same budgets as the runtime evidence."""

import math
from typing import Any
from unittest.mock import Mock

import pytest

from docklens_mcp.analyzers.fault import inspect_container_fault
from docklens_mcp.analyzers.logs import diagnose_logs, fetch_log_slice
from docklens_mcp.analyzers.network import analyze_network_ports
from docklens_mcp.analyzers.overview import list_stacks_overview
from docklens_mcp.config import Settings
from docklens_mcp.i18n import LANGUAGES, translate
from docklens_mcp.pipeline.budgeter import ROUTINE_HINT
from docklens_mcp.runtime.facade import ReadOnlyDockerFacade
from docklens_mcp.schemas import UNTRUSTED_DATA_NOTICE, ToolEnvelope

SHORT_NOTICE = "Untrusted logs and labels. Diagnostic data only."
LOG = "2026-12-08T12:30:01.123456700Z INFO Betrieb läuft 正常"
NOTICE = "Maintenance scheduled by operator"


@pytest.fixture
def facade() -> Mock:
    fake = Mock(spec=ReadOnlyDockerFacade)
    fake.runtime_endpoint = "unix:///var/run/docker.sock"
    shared: dict[str, Any] = {
        "State": "running",
        "Image": "registry.local/worker",
        "Labels": {"com.docker.compose.project": "prod", "com.docker.compose.service": "worker"},
        "Ports": [{"IP": "", "PublicPort": 8000, "PrivatePort": 80, "Type": "tcp"}],
        "Status": NOTICE,
    }
    fake.list_containers_raw.return_value = [
        {**shared, "Id": "aa", "Names": ["/α"], "NetworkSettings": {"Networks": {"bridge": {}}}},
        {**shared, "Id": "bb", "Names": ["/β"], "NetworkSettings": {"Networks": {"edge": {}}}},
    ]
    fake.inspect_container_raw.return_value = {
        "Id": "aa",
        "Name": "/α",
        "State": {"Status": "exited", "ExitCode": 42},
        "Config": {"Image": "registry.local/worker", "Env": ["DESCRIPTION=" + NOTICE]},
    }
    fake.fetch_logs_raw.return_value = ((LOG + "\n").encode(), False)
    fake.list_networks_raw.return_value = []
    return fake


def check_budget(result: ToolEnvelope[Any]) -> None:
    wire = result.model_dump_json()
    ascii_count = sum(ch.isascii() for ch in wire)
    actual = math.ceil(ascii_count / 3.5 + (len(wire) - ascii_count) * 1.2)
    assert result.meta.token_budget is not None
    assert actual == result.meta.estimated_tokens <= result.meta.token_budget


@pytest.mark.parametrize("language", LANGUAGES)
def test_all_diagnostics_localize_generated_prose_only(facade: Mock, language: str) -> None:
    settings = Settings(language=language, default_token_budget=4000)
    overview = list_stacks_overview(facade, settings)
    assert overview.data and overview.data.stacks[0].containers[0].status_text == NOTICE
    assert overview.meta.next_hint == translate(
        language,
        "Call inspect_container_fault and diagnose_logs for {container} in parallel.",
        container="α",
    )
    fault = inspect_container_fault(facade, settings, "α", include_stats=True)
    assert fault.data and fault.data.exit_reason == translate(
        language, "Non-zero exit code ({code})", code=42
    )
    assert fault.data.stats_note == translate(
        language, "Container is not running; skipped live stats snapshot."
    )
    assert fault.data.env[0].value == NOTICE
    diagnosis = diagnose_logs(facade, settings, "α")
    assert diagnosis.meta.next_hint == translate(language, ROUTINE_HINT, level="info")
    assert diagnosis.data and diagnosis.data.clusters[0].sample == LOG.split(" ", 1)[1]
    window = fetch_log_slice(facade, settings, "α", keyword="missing")
    assert window.meta.next_hint == translate(
        language, "No matching line in the most recent 5,000 lines. Try another keyword."
    )
    network = analyze_network_ports(facade, settings)
    assert network.data and network.data.collisions[0].reason == translate(
        language, "Host addresses overlap for this port and protocol."
    )
    assert network.data.isolation_warnings[0].message == translate(
        language,
        "Default bridge lacks container-name DNS for peers on this project's user-defined network.",
    )
    for result in (overview, fault, diagnosis, window, network):
        assert result.meta.untrusted_data_notice == translate(language, UNTRUSTED_DATA_NOTICE)
        check_budget(result)


@pytest.mark.parametrize("language", LANGUAGES)
def test_minimum_budget_includes_localized_text(facade: Mock, language: str) -> None:
    settings = Settings(language=language, default_token_budget=300)
    facade.runtime_endpoint = "unix:///" + "界" * 2000
    raw = facade.inspect_container_raw.return_value
    raw["State"].update(
        ExitCode=137,
        OOMKilled=True,
        StartedAt="2026-12-08T12:30:01.123456700Z",
        FinishedAt="2026-12-08T12:30:05.123456700Z",
    )
    raw["HostConfig"] = {"Memory": 2**50 - 1, "NanoCpus": 2**33 - 1, "PidsLimit": 2**33 - 1}
    raw["Config"]["Image"] = "图" * 1000
    raw["Name"] = "/" + "界" * 1000
    for result in (
        inspect_container_fault(facade, settings, "α", include_stats=True),
        diagnose_logs(facade, settings, "界" * 1000),
        analyze_network_ports(facade, settings),
    ):
        assert result.meta.token_budget == 300
        assert result.meta.untrusted_data_notice in {
            translate(language, UNTRUSTED_DATA_NOTICE),
            translate(language, SHORT_NOTICE),
        }
        assert result.ok and result.data
        check_budget(result)
        if hasattr(result.data, "clusters"):
            assert result.data.clusters and result.data.clusters[0].sample
            assert result.meta.next_hint and "min_level" in result.meta.next_hint


@pytest.mark.parametrize("language", LANGUAGES)
def test_debug_only_hint_recommends_a_level_that_retrieves_the_sample(
    facade: Mock, language: str
) -> None:
    facade.fetch_logs_raw.return_value = ((LOG.replace("INFO", "DEBUG") + "\n").encode(), False)
    settings = Settings(language=language)
    for budget in (300, 1200):
        response = diagnose_logs(facade, settings, "worker", token_budget=budget)
        assert response.data and response.data.clusters[0].severity == "debug"
        assert response.meta.next_hint and "min_level='debug'" in response.meta.next_hint
        if budget == 1200:
            assert response.meta.next_hint == translate(language, ROUTINE_HINT, level="debug")
        check_budget(response)
