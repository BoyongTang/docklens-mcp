"""Verify a built docklens-mcp wheel against a known Windows Engine fixture via stdio."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, TextContent

PIPE = "npipe:////./pipe/docker_engine"
MARKER = "PipeFixtureFailure"
CANARY = "fixture-pipe-demo-only"
ENV_KEY = "DOCKLENS_TEST_TOKEN"
DEFAULT_BUDGET = 4000
DIAGNOSIS_BUDGET = 800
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


class CheckFailed(Exception):
    """Messages from these checks are safe to include in the evidence report."""


def check(condition: bool, message: str) -> None:
    if not condition:
        raise CheckFailed(message)


async def call(
    client: ClientSession, name: str, args: dict[str, object], results: dict[str, dict[str, object]]
) -> dict[str, Any]:
    entry: dict[str, object] = {"passed": False}
    results[name] = entry
    reply = await client.call_tool(name, args)
    if not isinstance(reply, CallToolResult) or reply.is_error:
        raise CheckFailed(f"{name} returned an MCP error")
    if len(reply.content) != 1 or not isinstance(reply.content[0], TextContent):
        raise CheckFailed(f"{name} did not return one text representation")
    wire = reply.content[0].text
    data = reply.structured_content
    check(CANARY not in wire, f"{name} exposed the synthetic credential")
    check(isinstance(data, dict) and data == json.loads(wire), f"{name} response formats differ")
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
    ascii_count = sum(ch.isascii() for ch in wire)
    measured = math.ceil(ascii_count / 3.5 + (len(wire) - ascii_count) * 1.2)
    check(meta["runtime_endpoint"] == PIPE, f"{name} used a different runtime endpoint")
    check(
        meta["token_budget"] == BUDGETS[name]
        and meta["estimated_tokens"] == measured <= BUDGETS[name],
        f"{name} failed the full-envelope token check",
    )
    entry.update(
        endpoint=PIPE,
        estimated_tokens=measured,
        token_budget=BUDGETS[name],
        plaintext_canary_count=0,
    )
    payload = data["data"]
    if not isinstance(payload, dict):
        raise CheckFailed(f"{name} returned no diagnostic object")
    return payload


async def verify(wheel: Path, container: str, project: str, report: dict[str, object]) -> None:
    check(sys.platform == "win32", "This smoke test requires a native Windows host")
    uvx = shutil.which("uvx")
    if uvx is None:
        raise CheckFailed("uvx is unavailable")
    report.update(wheel=wheel.name, wheel_sha256=hashlib.sha256(wheel.read_bytes()).hexdigest())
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
            check(init.server_info.version == "0.1.0", "Unexpected MCP server version")
            report.update(server_version=init.server_info.version, protocol=init.protocol_version)
            listed = (await client.list_tools()).tools
            check(
                len(listed) == len(BUDGETS) and {t.name for t in listed} == set(BUDGETS),
                "Unexpected tools/list registry",
            )
            for tool in listed:
                hints = tool.annotations.model_dump(by_alias=True) if tool.annotations else {}
                check(all(hints.get(k) is v for k, v in HINTS.items()), "Wrong tool annotations")
                schema = tool.output_schema or {}
                check(
                    set(schema.get("properties", {})) == {"ok", "data", "error", "meta"},
                    "Missing output envelope schema",
                )
            report["validated_read_only_hints"] = len(listed) * len(HINTS)

            name = "list_stacks_overview"
            overview = await call(client, name, {"project_prefix": project}, checks)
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
            checks[name].update(passed=True, fixture_state="exited", is_abnormal=True)

            name = "inspect_container_fault"
            fault = await call(
                client, name, {"container": container, "include_stats": True}, checks
            )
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
            checks[name].update(passed=True, exit_code=42, stats_skipped=True, env_redacted=True)

            name = "diagnose_logs"
            diagnosis = await call(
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
            window = await call(client, name, {"container": container, "keyword": MARKER}, checks)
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

            name = "analyze_network_ports"
            network = await call(client, name, {"project_prefix": project}, checks)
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
    args = parser.parse_args()
    report: dict[str, object] = {"passed": False, "platform": sys.platform}
    try:
        asyncio.run(verify(args.wheel.resolve(strict=True), args.container, args.project, report))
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
