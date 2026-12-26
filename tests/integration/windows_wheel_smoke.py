"""Verify a built docklens-mcp wheel against a known Windows Engine fixture via stdio."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import re
import shutil
import sys
import tempfile
from email.parser import BytesHeaderParser
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, TextContent

PIPE = "npipe:////./pipe/docker_engine"
MARKER = "PipeFixtureFailure"
CANARY = "fixture-pipe-demo-only"
ENV_KEY = "DOCKLENS_TEST_TOKEN"
DEFAULT_BUDGET = 4000
DIAGNOSIS_BUDGET = 800
BILINGUAL = ("en", "zh")
TOP_TEN = ("en", "zh", "hi", "es", "ar", "fr", "bn", "pt", "id", "ur")
LANGUAGES_V030 = (
    "ar",
    "bg",
    "bn",
    "ca",
    "cs",
    "da",
    "de",
    "el",
    "en",
    "es",
    "et",
    "fi",
    "fr",
    "ga",
    "gsw",
    "hak-Hant",
    "he",
    "hi",
    "hr",
    "id",
    "is",
    "it",
    "ja",
    "ko",
    "lb",
    "lt",
    "lv",
    "mi",
    "ms",
    "mt",
    "nan-Hant",
    "nb",
    "nl",
    "nn",
    "pt",
    "sk",
    "sl",
    "sv",
    "ta",
    "tr",
    "ur",
    "yue-Hant",
    "zh",
    "zh-Hant",
)
RELEASE = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
DISPLAY = {
    "list_stacks_overview": (
        "Docker stack overview",
        "Group containers by Compose project, highlighting failed and unhealthy services.",
    ),
    "inspect_container_fault": (
        "Inspect container fault",
        "Explain exit status, limits, health checks, mounts, and sanitized environment.",
    ),
    "diagnose_logs": (
        "Diagnose container logs",
        "Cluster and redact a bounded log window, retaining early causes and frequent failures.",
    ),
    "fetch_log_slice": (
        "Fetch log slice",
        "Read sanitized context around a timestamp, latest literal match, or the log tail.",
    ),
    "analyze_network_ports": (
        "Analyze network ports",
        "Find overlapping Docker port declarations and isolated Compose network members.",
    ),
}
DISPLAY_DETAIL_V031 = {
    "list_stacks_overview": (
        "Start here to find a failing service. Unlabelled containers appear under "
        "_standalone. The 600-token overview prioritizes abnormal rows and preserves totals. "
        "Pass a returned ID to inspect_container_fault."
    ),
    "inspect_container_fault": (
        "Use after the overview to explain a crash or unhealthy container. Read the exit "
        "code, OOM flag and recent health checks. For application errors call diagnose_logs. "
        "An unknown ID returns CONTAINER_NOT_FOUND."
    ),
    "diagnose_logs": (
        "Use for repeated failures in one container. Clusters give counts, redacted samples "
        "and first_seen timestamps. Pass first_seen to fetch_log_slice for the surrounding "
        "lines."
    ),
    "fetch_log_slice": (
        "Read redacted lines in log order. A timestamp takes priority and a keyword refines "
        "the nearby anchor. A keyword alone searches up to 5,000 recent lines. Without "
        "either anchor, read the tail. Check anchor_matched and meta.truncation."
    ),
    "analyze_network_ports": (
        "Use for port conflicts or missing service DNS. Inspect bindings and collisions, "
        "including declarations on stopped containers. Isolation warnings flag "
        "default-bridge peers separated from a project's custom network. Host processes are "
        "outside Docker's view."
    ),
}
FETCH_SUMMARY_V032 = (
    "Read sanitized log excerpts around a timestamp, a keyword match, or the log tail."
)
DISPLAY_DETAIL_V032 = {
    "list_stacks_overview": (
        "Start here when the failing service is unknown; with a known name, call "
        "inspect_container_fault directly. Unlabelled containers fall under _standalone, which "
        "project_prefix can also match. Stacks are sorted by project name, so find failures "
        "through is_abnormal or only_abnormal rather than position. When rows are trimmed to the "
        "600-token budget, abnormal rows are kept first and all totals stay exact. Healthy "
        "running rows leave exit_code, oom_killed and restart_count null until inspected."
    ),
    "inspect_container_fault": (
        "Use after the overview, or with a known name, to explain a crash, OOM kill, restart loop "
        "or failing health check. For errors written by the application, call diagnose_logs "
        "instead. It reports current health and up to three recent probe results. include_env "
        "adds up to 40 entries with recognized secrets masked; ordinary values stay visible. "
        "include_stats requests one CPU, memory and PID-count snapshot from a running container. "
        "To fit the configured token budget, env entries, mounts, probe results and then stats "
        "are dropped in that order. An unknown name returns CONTAINER_NOT_FOUND, with close "
        "matches when any exist."
    ),
    "diagnose_logs": (
        "Use for repeated failures in one container; to read the surrounding lines, use "
        "fetch_log_slice instead. It scans at most tail_scan_limit recent lines from since "
        "onward, so widen both for older incidents; since is applied at whole-second precision. "
        "At the default warn level, a nonempty window holding only info or debug lines returns "
        "recent routine clusters and a hint; an empty window returns neither. Clusters give "
        "counts, redacted samples and first_seen; pass first_seen to fetch_log_slice as "
        "around_timestamp. Raise token_budget when meta.truncation reports omitted clusters."
    ),
    "fetch_log_slice": (
        "Use after diagnose_logs to read the lines around a cluster; for an unexplained failure, "
        "start with diagnose_logs. Recognized secrets are masked, terminal overwrites keep their "
        "final text and an oversized line may be shortened. around_timestamp wins and searches 60 "
        "s, then 300 s, either side; an added keyword moves the anchor to the nearest match "
        "within 200 lines, else the anchor stays on the timestamp. A keyword alone scans the last "
        "5,000 lines; occurrence picks the first or latest match. With neither, it reads up to "
        "max(1, before_lines + after_lines) lines from the end. The result can be empty. since "
        "bounds every mode. Output stays within 1,600 tokens, keeping lines nearest the anchor. "
        "anchor_matched means an anchor line was found, not that the keyword matched."
    ),
    "analyze_network_ports": (
        "Use for port-already-allocated errors or a service that cannot reach a peer by name; for "
        "crashes, use inspect_container_fault. Bindings include declarations on stopped "
        "containers. project_prefix filters containers before collision checks, so omit it to "
        "catch clashes across projects; write one port as 8080-8080. Isolation warnings flag "
        "running Compose containers left on the default bridge while peers share a custom "
        "network. Docker cannot see host processes, so an empty collision list does not clear "
        "them."
    ),
}
NEXT_HINT = "Call inspect_container_fault and diagnose_logs for {container} in parallel."
EXIT_REASON = "Non-zero exit code ({code})"
INVALID_RANGE = 'Use a port range such as "18000-18999" within 1-65535.'
REMEDIATION = "Check the input format and retry."
HINTS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}
BUDGETS = {
    "list_stacks_overview": 600,
    "inspect_container_fault": DEFAULT_BUDGET,
    "diagnose_logs": DIAGNOSIS_BUDGET,
    "fetch_log_slice": 1600,
    "analyze_network_ports": DEFAULT_BUDGET,
}
OPTIONAL_INPUTS: dict[str, dict[str, object]] = {
    "list_stacks_overview": {"project_prefix": None, "only_abnormal": False},
    "inspect_container_fault": {"include_env": True, "include_stats": False},
    "diagnose_logs": {
        "since": "15m",
        "tail_scan_limit": 2000,
        "min_level": "warn",
        "token_budget": None,
    },
    "fetch_log_slice": {
        "around_timestamp": None,
        "keyword": None,
        "before_lines": 20,
        "after_lines": 30,
        "since": None,
        "occurrence": "latest",
    },
    "analyze_network_ports": {"project_prefix": None, "port_range": None},
}


class CheckFailed(Exception):
    """Messages from these checks are safe to include in the evidence report."""


def check(condition: bool, message: str) -> None:
    if not condition:
        raise CheckFailed(message)


def check_inputs(tool: str, schema: dict[str, Any], catalog: dict[str, str]) -> int:
    """Check the published input contract independently of the wheel's implementation."""
    required = (
        {"container"}
        if tool in {"inspect_container_fault", "diagnose_logs", "fetch_log_slice"}
        else set()
    )
    defaults = OPTIONAL_INPUTS[tool]
    fields = schema.get("properties", {})
    check(set(schema.get("required", [])) == required, f"{tool} required inputs changed")
    check(set(fields) == required | defaults.keys(), f"{tool} input names changed")
    for key, field in fields.items():
        if key in defaults:
            check("default" in field and field["default"] == defaults[key], f"{tool}.{key} default")
        check(
            field.get("description") in catalog.values() and bool(field.get("examples")),
            f"{tool}.{key} needs a localized description and examples",
        )
    return len(fields)


def expected_paragraphs(tool: str, version: str, catalog: dict[str, str]) -> list[str]:
    """Select the English description paragraphs that the wheel under test must register."""
    release = tuple(map(int, version.split(".")))
    summary = DISPLAY[tool][1]
    if release < (0, 3, 1):
        return [summary]
    current = [
        FETCH_SUMMARY_V032 if tool == "fetch_log_slice" else summary,
        DISPLAY_DETAIL_V032[tool],
    ]
    published = [DISPLAY_DETAIL_V031[tool]]
    if tool != "fetch_log_slice":
        published.insert(0, summary)
    if release >= (0, 3, 2):
        check(all(p in catalog for p in current), f"{tool} missing current description keys")
        return current
    # Version 0.3.1 covers the published wheel and candidates built before the release bump.
    # The packaged catalog shows which contract the wheel carries; neither set is assumed.
    for paragraphs in (published, current):
        if all(p in catalog for p in paragraphs):
            return paragraphs
    raise CheckFailed(f"{tool} description keys are missing from the packaged catalog")


async def envelope(client: ClientSession, name: str, args: dict[str, object]) -> dict[str, Any]:
    reply = await client.call_tool(name, args)
    if not isinstance(reply, CallToolResult) or reply.is_error:
        raise CheckFailed(f"{name} returned an MCP error")
    if len(reply.content) != 1 or not isinstance(reply.content[0], TextContent):
        raise CheckFailed(f"{name} did not return one text representation")
    wire = reply.content[0].text
    data = reply.structured_content
    check(CANARY not in wire, f"{name} exposed the synthetic credential")
    if not isinstance(data, dict) or data != json.loads(wire):
        raise CheckFailed(f"{name} response formats differ")
    ascii_count = sum(ch.isascii() for ch in wire)
    measured = math.ceil(ascii_count / 3.5 + (len(wire) - ascii_count) * 1.2)
    meta = data["meta"]
    check(
        meta["token_budget"] == BUDGETS[name]
        and meta["estimated_tokens"] == measured <= BUDGETS[name],
        f"{name} failed the full-envelope token check",
    )
    return data


async def call(
    client: ClientSession, name: str, args: dict[str, object], results: dict[str, dict[str, object]]
) -> dict[str, Any]:
    entry: dict[str, object] = {"passed": False}
    results[name] = entry
    data = await envelope(client, name, args)
    if not data["ok"]:
        # Report only known codes. A daemon message may contain diagnostic data.
        code = (data["error"] or {}).get("code")
        if code in {
            "RUNTIME_UNREACHABLE",
            "PERMISSION_DENIED",
            "CONTAINER_NOT_FOUND",
            "DAEMON_TIMEOUT",
            "INVALID_ARGUMENT",
            "INTERNAL_ERROR",
        }:
            entry["error_code"] = code
        raise CheckFailed(f"{name} returned an unsuccessful envelope")
    meta = data["meta"]
    check(meta["runtime_endpoint"] == PIPE, f"{name} used a different runtime endpoint")
    entry.update(
        endpoint=PIPE,
        estimated_tokens=meta["estimated_tokens"],
        token_budget=BUDGETS[name],
        plaintext_canary_count=0,
    )
    payload = data["data"]
    if not isinstance(payload, dict):
        raise CheckFailed(f"{name} returned no diagnostic object")
    return data


async def verify_language(
    uvx: str,
    wheel: Path,
    version: str,
    language: str,
    catalog: dict[str, str] | None,
    container: str,
    project: str,
    report: dict[str, object],
) -> None:
    checks: dict[str, dict[str, object]] = {}
    report["tools"] = checks

    with tempfile.TemporaryDirectory(prefix="docklens-wheel-") as directory:
        launch = StdioServerParameters(
            command=uvx,
            args=["--isolated", "--python", sys.executable, "--from", str(wheel), "docklens-mcp"],
            cwd=directory,
            # mcp's default allowlist omits PYTHONPATH and VIRTUAL_ENV. Keep user-site
            # packages disabled as well, so the process tests the installed wheel.
            env={
                "DOCKLENS_DOCKER_HOST": PIPE,
                "DOCKLENS_LANGUAGE": language,
                "DOCKLENS_DEFAULT_TOKEN_BUDGET": str(DEFAULT_BUDGET),
                "PYTHONNOUSERSITE": "1",
            },
        )
        async with (
            stdio_client(launch) as (read, write),
            ClientSession(read, write, read_timeout_seconds=90) as client,
        ):
            init = await client.initialize()
            check(init.server_info.name == "docklens-mcp", "Unexpected MCP server")
            check(init.server_info.version == version, "Unexpected MCP server version")
            report.update(server_version=init.server_info.version, protocol=init.protocol_version)
            listed = (await client.list_tools()).tools
            check(
                len(listed) == len(BUDGETS) and {t.name for t in listed} == set(BUDGETS),
                "Unexpected tools/list registry",
            )
            validate_inputs = tuple(map(int, version.split("."))) >= (0, 3, 1)
            validated_inputs = 0
            for tool in listed:
                hints = tool.annotations.model_dump(by_alias=True) if tool.annotations else {}
                check(all(hints.get(k) is v for k, v in HINTS.items()), "Wrong tool annotations")
                if catalog is not None:
                    if validate_inputs:
                        validated_inputs += check_inputs(tool.name, tool.input_schema, catalog)
                    title, _ = DISPLAY[tool.name]
                    paragraphs = expected_paragraphs(tool.name, version, catalog)
                    description = " ".join(paragraphs)
                    translated = " ".join(catalog[p] for p in paragraphs)
                    check(
                        hints.get("title") == catalog[title] and tool.description == translated,
                        f"{tool.name} returned unexpected localized metadata for {language}",
                    )
                    if language != "en":
                        check(
                            hints["title"] != title and tool.description != description,
                            f"{tool.name} silently fell back to English for {language}",
                        )
                    if tool.name == "list_stacks_overview":
                        report["overview_title"] = hints["title"]
                        report["overview_description"] = tool.description
                schema = tool.output_schema or {}
                check(
                    set(schema.get("properties", {})) == {"ok", "data", "error", "meta"},
                    "Missing output envelope schema",
                )
            report["validated_read_only_hints"] = len(listed) * len(HINTS)
            report["validated_inputs"] = validated_inputs

            name = "list_stacks_overview"
            overview_reply = await call(client, name, {"project_prefix": project}, checks)
            overview = overview_reply["data"]
            brief = next(
                (
                    c
                    for stack in overview["stacks"]
                    if stack["project"] == project
                    for c in stack["containers"]
                    if c["name"] == container
                ),
                None,
            )
            check(
                brief is not None and brief["state"] == "exited" and brief["is_abnormal"] is True,
                "Fixture is missing from abnormal containers in the requested project",
            )
            if catalog is not None:
                check(
                    overview_reply["meta"]["next_hint"]
                    == catalog[NEXT_HINT].format(container=container),
                    "Wrong localized overview guidance",
                )
            checks[name].update(passed=True, fixture_state="exited", is_abnormal=True)

            name = "inspect_container_fault"
            fault_reply = await call(
                client, name, {"container": container, "include_stats": True}, checks
            )
            fault = fault_reply["data"]
            check(
                fault["name"] == container and fault["compose_project"] == project, "Wrong fixture"
            )
            check(fault["exit_code"] == 42 and fault["stats"] is None, "Wrong exit diagnosis")
            check(
                any(
                    e["key"] == ENV_KEY and e["redacted"] is True and e["value"] == "[REDACTED]"
                    for e in fault["env"]
                ),
                "Fixture environment credential was not present in masked form",
            )
            if catalog is not None:
                check(
                    fault["exit_reason"] == catalog[EXIT_REASON].format(code=42),
                    "Wrong localized exit reason",
                )
                checks[name]["exit_reason"] = fault["exit_reason"]
            checks[name].update(passed=True, exit_code=42, stats_skipped=True, env_redacted=True)

            name = "diagnose_logs"
            diagnosis_reply = await call(
                client,
                name,
                {
                    "container": container,
                    "since": "1h",
                    "min_level": "error",
                    "token_budget": DIAGNOSIS_BUDGET,
                },
                checks,
            )
            diagnosis = diagnosis_reply["data"]
            hits = [
                c
                for c in diagnosis["clusters"]
                if c["severity"] == "error" and MARKER in c["sample"] and c["count"] >= 2
            ]
            check(bool(hits), "Fixture errors were not clustered with their repeat count")
            checks[name].update(
                passed=True,
                marker=MARKER,
                repeated_errors=hits[0]["count"],
                scanned_lines=diagnosis["scanned_lines"],
            )

            name = "fetch_log_slice"
            window_reply = await call(
                client, name, {"container": container, "keyword": MARKER}, checks
            )
            window = window_reply["data"]
            anchors = [line for line in window["lines"] if line["is_anchor"]]
            check(
                window["mode"] == "keyword"
                and window["anchor_matched"] is True
                and len(anchors) == 1
                and MARKER in anchors[0]["content"],
                "Log slice did not identify the fixture marker as its anchor",
            )
            check(
                "DOCKLENS_TEST_TOKEN=[REDACTED]" in anchors[0]["content"],
                "Fixture credential masking not visible at the anchor",
            )
            checks[name].update(
                passed=True,
                marker=MARKER,
                anchor_line=anchors[0]["line_no"],
                anchor_credential_redacted=True,
            )
            if validate_inputs:
                # Follow the actual guidance using the first_seen value from this run.
                first_seen = hits[0]["first_seen"]
                check(bool(first_seen), "The fixture cluster has no timestamp")
                context = await envelope(
                    client,
                    name,
                    {
                        "container": container,
                        "around_timestamp": first_seen,
                        "before_lines": 0,
                        "after_lines": 0,
                    },
                )
                check(
                    context["ok"] and context["meta"]["runtime_endpoint"] == PIPE,
                    "Timestamp lookup failed on the Windows pipe",
                )
                rows = context["data"]["lines"]
                check(
                    len(rows) == 1
                    and rows[0]["is_anchor"]
                    and rows[0]["timestamp"] == first_seen
                    and MARKER in rows[0]["content"]
                    and "DOCKLENS_TEST_TOKEN=[REDACTED]" in rows[0]["content"],
                    "Cluster first_seen did not retrieve the masked fixture event",
                )
                checks[name]["first_seen_verified"] = True

            name = "analyze_network_ports"
            network_reply = await call(client, name, {"project_prefix": project}, checks)
            network = network_reply["data"]
            attached = [
                net["network_name"]
                for net in network["networks"]
                if any(
                    member["container_name"] == container and member["compose_project"] == project
                    for member in net["members"]
                )
            ]
            check(network["host_process_visibility"] == "docker_only", "Unexpected host visibility")
            check(bool(attached), "Fixture membership missing from Docker network topology")
            matching_port = any(
                row["container_name"] == container
                and row["host_port"] == 18991
                and row["container_port"] == "8080/tcp"
                for row in network["port_bindings"]
            )
            check(matching_port, "Fixture host port declaration was not recovered")
            checks[name].update(
                passed=True, network_names=attached, host_port=18991, container_port="8080/tcp"
            )

            if catalog is not None:
                invalid = await envelope(client, name, {"port_range": "0-0"})
                error = invalid["error"] or {}
                check(
                    invalid["ok"] is False
                    and error.get("code") == "INVALID_ARGUMENT"
                    and error.get("message") == catalog[INVALID_RANGE]
                    and error.get("remediation") == catalog[REMEDIATION],
                    "Wrong localized INVALID_ARGUMENT envelope",
                )
                report["invalid_argument"] = {
                    "code": error["code"],
                    "message": error["message"],
                    "remediation": error["remediation"],
                    "estimated_tokens": invalid["meta"]["estimated_tokens"],
                }


async def verify(
    wheel: Path, version: str | None, container: str, project: str, report: dict[str, object]
) -> None:
    check(sys.platform == "win32", "This smoke test requires a native Windows host")
    uvx = shutil.which("uvx")
    if uvx is None:
        raise CheckFailed("uvx is unavailable")
    match = re.fullmatch(rf"docklens_mcp-({RELEASE})-py3-none-any\.whl", wheel.name)
    if match is None:
        raise CheckFailed("Unexpected wheel filename")
    expected = match[1]
    check(version is None or version == expected, "Wheel filename does not match requested version")
    version_tuple = tuple(map(int, expected.split(".")))
    check(expected == "0.1.0" or version_tuple >= (0, 2, 0), "Unsupported wheel version")
    report.update(wheel=wheel.name, wheel_sha256=hashlib.sha256(wheel.read_bytes()).hexdigest())
    with ZipFile(wheel) as package:
        metadata = BytesHeaderParser().parsebytes(
            package.read(f"docklens_mcp-{expected}.dist-info/METADATA")
        )
        check(
            metadata["Name"] == "docklens-mcp" and metadata["Version"] == expected,
            "Unexpected wheel metadata",
        )
        catalogs = {
            p
            for p in package.namelist()
            if p.startswith("docklens_mcp/locales/") and p.endswith(".json")
        }
        languages: tuple[str, ...] = ("en",)
        if version_tuple >= (0, 3, 3) or (
            version_tuple == (0, 3, 2)
            and catalogs == {f"docklens_mcp/locales/{tag}.json" for tag in BILINGUAL}
        ):
            languages = BILINGUAL
        elif version_tuple >= (0, 3, 0):
            languages = LANGUAGES_V030
        elif version_tuple >= (0, 2, 0):
            languages = TOP_TEN
        evidence: dict[str, dict[str, object]] = {}
        if len(languages) > 1:
            check(
                catalogs == {f"docklens_mcp/locales/{tag}.json" for tag in languages},
                "Unexpected wheel language catalogs",
            )
            report["languages"] = evidence
        for language in languages:
            catalog = None
            if len(languages) > 1:
                catalog = json.loads(package.read(f"docklens_mcp/locales/{language}.json"))
                summary: dict[str, object] = {"passed": False}
                evidence[language] = summary
                sys.stdout.write(f"Verifying Windows fixture with language={language}\n")
                sys.stdout.flush()
            else:
                summary = report  # Keep the v0.1.0 replay evidence format.
            await verify_language(
                uvx, wheel, expected, language, catalog, container, project, summary
            )
            summary["passed"] = True


def failure_summary(exc: BaseException) -> str:
    if isinstance(exc, BaseExceptionGroup):
        return "; ".join(failure_summary(child) for child in exc.exceptions)
    return str(exc) if isinstance(exc, CheckFailed) else type(exc).__name__


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("container")
    parser.add_argument("project")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--wheel-version", help="Release version expected in the supplied wheel.")
    args = parser.parse_args()
    report: dict[str, object] = {"passed": False, "platform": sys.platform}
    try:
        asyncio.run(
            verify(
                args.wheel.resolve(strict=True),
                args.wheel_version,
                args.container,
                args.project,
                report,
            )
        )
    except Exception as exc:
        report["failure"] = failure_summary(exc)
    else:
        report["passed"] = True
    output = json.dumps(report, indent=2, ensure_ascii=True) + "\n"
    if args.report is not None:
        args.report.write_text(output, encoding="utf-8")
    sys.stdout.write(output)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
