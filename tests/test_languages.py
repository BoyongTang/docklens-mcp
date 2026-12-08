import json
import os
import string
import sys
from importlib.resources import files
from typing import Any

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, TextContent

from docklens_mcp.config import Settings
from docklens_mcp.i18n import LANGUAGES, translate
from docklens_mcp.pipeline.budgeter import estimate_tokens

TITLE = "Diagnose container logs"
DESCRIPTION = (
    "Cluster and redact a bounded log window, retaining early causes and frequent failures."
)
ARGUMENT = "Container name or short ID."
SINCE_ERROR = "Use a duration such as 15m or 2h, or an RFC3339 timestamp."
RETRY = "Check the input format and retry."


def load_catalog(tag: str) -> dict[str, str]:
    path = files("docklens_mcp").joinpath("locales", f"{tag}.json")
    messages: dict[str, str] = json.loads(path.read_text(encoding="utf-8"))
    return messages


def placeholders(text: str) -> set[str]:
    return {field for _, field, _, _ in string.Formatter().parse(text) if field is not None}


@pytest.mark.parametrize("tag", LANGUAGES)
def test_catalog_covers_english_and_keeps_substitutions(tag: str) -> None:
    catalog, baseline = load_catalog(tag), load_catalog("en")
    assert catalog.keys() == baseline.keys()
    for key, value in catalog.items():
        assert value.strip() and placeholders(key) == placeholders(value)
        if tag != "en":
            assert key != value


@pytest.mark.parametrize(
    "value,expected", [("zh-Hans-CN", "zh"), ("pt_BR", "pt"), ("AR", "ar"), ("ur-PK", "ur")]
)
def test_language_tags(value: str, expected: str) -> None:
    assert Settings.from_env({"DOCKLENS_LANGUAGE": value}).language == expected


def test_unknown_language_uses_english(caplog: pytest.LogCaptureFixture) -> None:
    assert Settings.from_env({"DOCKLENS_LANGUAGE": "../private"}).language == "en"
    assert "DOCKLENS_LANGUAGE" in caplog.text and "private" not in caplog.text


@pytest.mark.parametrize("tag", LANGUAGES)
async def test_localized_stdio_registration_and_errors(tag: str) -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "docklens_mcp"],
        env={**os.environ, "DOCKLENS_LANGUAGE": tag},
    )
    async with (
        stdio_client(params) as (read, write),
        ClientSession(read, write, read_timeout_seconds=25) as client,
    ):
        info = await client.initialize()
        assert info.instructions == translate(
            tag,
            "Read-only local Docker and Compose diagnostics. Start with list_stacks_overview, "
            "then inspect_container_fault and diagnose_logs. Use fetch_log_slice for context.",
        )
        tools = (await client.list_tools()).tools
        assert len(tools) == 5
        log_tool = next(tool for tool in tools if tool.name == "diagnose_logs")
        assert log_tool.annotations and log_tool.annotations.title == translate(tag, TITLE)
        assert log_tool.description == translate(tag, DESCRIPTION)
        assert log_tool.input_schema["properties"]["container"]["description"] == translate(
            tag, ARGUMENT
        )
        cases: list[tuple[dict[str, Any], str]] = [
            (
                {"container": "demo", "since": "sensitive-input-value", "token_budget": 300},
                translate(tag, SINCE_ERROR),
            ),
            (
                {"container": "demo", "tail_scan_limit": 1},
                translate(
                    tag,
                    "Invalid arguments for {tool}. Check the tool input schema.",
                    tool="diagnose_logs",
                ),
            ),
        ]
        for args, expected in cases:
            result = await client.call_tool("diagnose_logs", args)
            assert isinstance(result, CallToolResult) and not result.is_error
            assert isinstance(result.content[0], TextContent)
            wire = result.content[0].text
            envelope = result.structured_content
            assert "sensitive-input-value" not in wire
            assert json.loads(wire) == envelope and envelope["ok"] is False
            assert envelope["error"]["code"] == "INVALID_ARGUMENT"
            assert envelope["error"]["message"] == expected
            assert envelope["error"]["remediation"] == translate(tag, RETRY)
            assert estimate_tokens(wire) == envelope["meta"]["estimated_tokens"] <= 300
