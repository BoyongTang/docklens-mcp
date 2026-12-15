import importlib.util
import json
from importlib.resources import files
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, TextContent

from docklens_mcp import __version__, server
from docklens_mcp.config import Settings
from docklens_mcp.pipeline.budgeter import estimate_tokens
from docklens_mcp.runtime.facade import ReadOnlyDockerFacade

SMOKE = Path(__file__).parent / "integration" / "windows_wheel_smoke.py"


def load_smoke() -> ModuleType:
    spec = importlib.util.spec_from_file_location("windows_wheel_smoke", SMOKE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def english_catalog() -> dict[str, str]:
    path = files("docklens_mcp").joinpath("locales", "en.json")
    catalog: dict[str, str] = json.loads(path.read_text(encoding="utf-8"))
    return catalog


async def test_smoke_expectations_match_registered_descriptions() -> None:
    smoke = load_smoke()
    catalog = english_catalog()
    validated = 0
    for tool in await server.mcp.list_tools():
        paragraphs = smoke.expected_paragraphs(tool.name, __version__, catalog)
        assert tool.description == " ".join(paragraphs)
        assert paragraphs == smoke.expected_paragraphs(tool.name, "0.3.2", catalog)
        validated += smoke.check_inputs(tool.name, tool.input_schema, catalog)
    assert validated == 19


async def test_every_advertised_example_runs_through_the_registered_handler() -> None:
    facade = Mock(spec=ReadOnlyDockerFacade)
    facade.runtime_endpoint = "unix:///var/run/docker.sock"
    facade.list_containers_raw.return_value = []
    facade.list_networks_raw.return_value = []
    facade.inspect_container_raw.return_value = {
        "Id": "aaabbbccc111",
        "Name": "/shop-api-1",
        "State": {"Status": "exited", "ExitCode": 42},
        "Config": {"Image": "example", "Env": ["TOKEN=example-canary"]},
    }
    facade.fetch_logs_raw.return_value = (
        b"2026-12-08T10:02:11Z ERROR MemoryError token=example-canary\n",
        False,
    )
    app = server.AppContext(Settings(), Mock(facade=facade))
    context = Context[server.AppContext](
        request_context=Mock(lifespan_context=app), mcp_server=server.mcp
    )
    for tool in await server.mcp.list_tools():
        fields = tool.input_schema["properties"]
        arguments = {key: field["examples"][0] for key, field in fields.items()}
        cases = [arguments]
        for key, field in fields.items():
            cases.extend({**arguments, key: value} for value in field["examples"][1:])
        for case in cases:
            reply = await server.mcp.call_tool(tool.name, case, context)
            assert isinstance(reply, CallToolResult) and not reply.is_error
            assert isinstance(reply.content[0], TextContent)
            wire = reply.content[0].text
            envelope = json.loads(wire)
            assert envelope == reply.structured_content and envelope["ok"] is True
            assert "example-canary" not in wire
            meta = envelope["meta"]
            assert meta["estimated_tokens"] == estimate_tokens(wire) <= meta["token_budget"]


@pytest.mark.parametrize("tool", ["list_stacks_overview", "fetch_log_slice"])
def test_smoke_still_replays_the_published_031_wheel(tool: str) -> None:
    smoke = load_smoke()
    published = {
        text: text
        for name in smoke.DISPLAY
        for text in (smoke.DISPLAY[name][1], smoke.DISPLAY_DETAIL_V031[name])
    }
    expected = [smoke.DISPLAY_DETAIL_V031[tool]]
    if tool != "fetch_log_slice":
        expected.insert(0, smoke.DISPLAY[tool][1])
    assert smoke.expected_paragraphs(tool, "0.3.1", published) == expected
    assert smoke.expected_paragraphs(tool, "0.1.0", {}) == [smoke.DISPLAY[tool][1]]
    with pytest.raises(smoke.CheckFailed):
        smoke.expected_paragraphs(tool, "0.3.1", {})
    with pytest.raises(smoke.CheckFailed, match="current description"):
        smoke.expected_paragraphs(tool, "0.3.2", published)
