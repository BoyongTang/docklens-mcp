import json
import os
import re
import runpy
import string
import sys
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, TextContent

from docklens_mcp import __version__
from docklens_mcp.config import Settings
from docklens_mcp.i18n import LANGUAGES, translate
from docklens_mcp.pipeline.budgeter import estimate_tokens
from docklens_mcp.schemas import LogDiagnosisData, ToolEnvelope

TITLE = "Diagnose container logs"
DESCRIPTION = (
    "Cluster and redact a bounded log window, retaining early causes and frequent failures."
)
LOG_GUIDANCE = (
    "Use for repeated failures in one container; to read the surrounding lines, use "
    "fetch_log_slice instead. It scans at most tail_scan_limit recent lines from since onward, so "
    "widen both for older incidents; since is applied at whole-second precision. At the default "
    "warn level, a nonempty window holding only info or debug lines returns recent routine "
    "clusters and a hint; an empty window returns neither. Clusters give counts, redacted samples "
    "and first_seen; pass first_seen to fetch_log_slice as around_timestamp. Raise token_budget "
    "when meta.truncation reports omitted clusters."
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
    "value,expected",
    [
        ("en", "en"),
        ("en-US", "en"),
        ("en_GB", "en"),
        ("EN-latn-us", "en"),
        ("zh", "zh"),
        ("zh-Hans-CN", "zh"),
        ("ZH_hAnT_cn", "zh"),
        ("zh-TW", "zh"),
        ("zh-HK", "zh"),
        ("zh-MO", "zh"),
        ("zh-Hans-HK", "zh"),
        ("cmn-TW", "zh"),
        ("zh-CN", "zh"),
        ("zh-u-ca-chinese", "zh"),
        ("zh-SG", "zh"),
        ("zh-TW-u-ca-chinese", "zh"),
        ("zh-cmn-Hant-TW", "zh"),
    ],
)
def test_language_tags(value: str, expected: str) -> None:
    assert Settings.from_env({"DOCKLENS_LANGUAGE": value}).language == expected


@pytest.mark.parametrize(
    "tag",
    [
        "../private",
        "zh/../../private",
        "zh-Latn",
        "yue-Hans",
        "yue-HK",
        "en--US",
        "fr",
        "ja",
        "pt_BR",
        "no-NO",
    ],
)
def test_unknown_language_uses_english(tag: str, caplog: pytest.LogCaptureFixture) -> None:
    assert Settings.from_env({"DOCKLENS_LANGUAGE": tag}).language == "en"
    assert "DOCKLENS_LANGUAGE" in caplog.text and "private" not in caplog.text


@pytest.mark.parametrize(
    ("tag", "optimized"), [(tag, False) for tag in LANGUAGES] + [("en", True), ("zh", True)]
)
async def test_localized_stdio_registration_and_errors(tag: str, optimized: bool) -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=(["-OO"] if optimized else []) + ["-m", "docklens_mcp"],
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
        assert (
            log_tool.description == f"{translate(tag, DESCRIPTION)} {translate(tag, LOG_GUIDANCE)}"
        )
        catalog = load_catalog(tag)
        for tool in tools:
            assert tool.description and tool.description.strip()
            for field in tool.input_schema["properties"].values():
                assert field["description"] in catalog.values()
                assert field["examples"]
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


def test_github_guides_match_supported_languages() -> None:
    root = Path(__file__).resolve().parents[1]
    homepage = (root / "README.md").read_text(encoding="utf-8")
    directory = root / "docs" / "readme"
    github = "https://github.com/BoyongTang/docklens-mcp/blob/main/"
    smoke = runpy.run_path(str(root / "tests/integration/windows_wheel_smoke.py"))
    expected = smoke["expected_languages"]
    previous = set(expected((0, 3, 2)))
    assert len(previous) == 44
    assert expected((0, 1, 0)) == ("en",) and len(expected((0, 2, 0))) == 10
    assert expected(tuple(map(int, __version__.split(".")))) == LANGUAGES == ("en", "zh")
    assert {p.stem for p in directory.glob("*.md")} == previous
    active = {
        p.stem for p in directory.glob("*.md") if "mcpServers" in p.read_text(encoding="utf-8")
    }
    assert active == set(LANGUAGES)
    for old in previous - active:
        page = (directory / f"{old}.md").read_text(encoding="utf-8")
        archive = github.replace("/main/", "/v0.3.2/") + f"docs/readme/{old}.md"
        assert re.findall(r"\]\(([^)]+)\)", page) == [archive, "en.md", "zh.md"]
        assert "DOCKLENS_LANGUAGE" not in page and f"docs/readme/{old}.md" not in homepage
    assert f"[简体中文]({github}docs/readme/zh.md)" in homepage.split("## Quick start")[0]
    assert "<!-- mcp-name: io.github.BoyongTang/docklens-mcp -->" in homepage
    assert "\nuvx docklens-mcp\n" in homepage
    for target in re.findall(r"\]\(([^)]+)\)", homepage):
        assert target.startswith("https://"), target
        if target.startswith(github):
            assert (root / target.removeprefix(github).split("#")[0]).is_file(), target
    for tag in LANGUAGES:
        path = directory / f"{tag}.md"
        assert f"]({github}{path.relative_to(root).as_posix()})" in homepage
        guide = path.read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^)]+)\)", guide):
            if not target.startswith("https://"):
                assert (path.parent / target.split("#")[0]).is_file(), (tag, target)
        configs = []
        for block in re.findall(r"```json\n(.+?)\n```", guide, re.S):
            example = json.loads(block)
            if "mcpServers" in example:
                configs.append(example)
            else:
                sample = ToolEnvelope[LogDiagnosisData].model_validate(example)
                assert sample.ok and sample.data and sample.meta.estimated_tokens > 0
        assert configs and all(
            example["mcpServers"]["docklens"]["env"]["DOCKLENS_LANGUAGE"] == tag
            for example in configs
        )
        primary = configs[0]["mcpServers"]["docklens"]
        assert (primary["command"], primary["args"]) == ("uvx", ["docklens-mcp"]), tag
        for term in (
            "list_stacks_overview",
            "inspect_container_fault",
            "diagnose_logs",
            "fetch_log_slice",
            "since",
            'occurrence="latest"',
            '"first"',
            "analyze_network_ports",
            "DOCKLENS_DOCKER_HOST",
            "DOCKLENS_TIMEOUT_SEC",
            "DOCKLENS_DEFAULT_TOKEN_BUDGET",
            "DOCKLENS_MAX_RAW_LOG_BYTES",
            "DOCKLENS_EXTRA_REDACT_KEYS",
            "DOCKLENS_LOG_LEVEL",
            "156,198",
            "98.08%",
            "MemoryError",
            "uv build",
            "uv run mypy",
            "benchmarks/run_token_bench.py",
            f"docklens_mcp-{__version__}-py3-none-any.whl",
        ):
            assert term in guide, (tag, term)
