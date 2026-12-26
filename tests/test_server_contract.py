import ast
import asyncio
import json
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from mcp.types import LATEST_PROTOCOL_VERSION, CallToolResult

from docklens_mcp import __version__, server
from docklens_mcp.config import Settings
from docklens_mcp.pipeline.budgeter import estimate_tokens
from docklens_mcp.runtime.facade import ReadOnlyDockerFacade, RuntimeFailure
from docklens_mcp.runtime.manager import RuntimeManager
from docklens_mcp.schemas import ErrorPayload, ResponseMeta, ToolEnvelope

TOOLS = {
    "list_stacks_overview",
    "inspect_container_fault",
    "diagnose_logs",
    "fetch_log_slice",
    "analyze_network_ports",
}
HINTS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}


async def test_tool_registry() -> None:
    registered = await server.mcp.list_tools()
    assert {tool.name for tool in registered} == TOOLS
    for tool in registered:
        assert tool.annotations is not None
        hints = tool.annotations.model_dump(by_alias=True)
        assert {key: hints[key] for key in HINTS} == HINTS
        assert "ctx" not in tool.input_schema["properties"]
        assert tool.output_schema is not None
        assert set(tool.output_schema["properties"]) == {"ok", "data", "error", "meta"}


async def test_worker_thread_and_internal_error(caplog: pytest.LogCaptureFixture) -> None:
    loop_thread = threading.get_ident()

    def crash() -> ToolEnvelope[str]:
        assert threading.get_ident() != loop_thread
        raise LookupError("sensitive daemon response")

    with caplog.at_level(logging.ERROR):
        result = await server._call(crash, 300)
    response = result.structured_content
    assert response["error"]["code"] == "INTERNAL_ERROR"
    assert "LookupError" in response["error"]["message"]
    assert "sensitive daemon response" not in result.model_dump_json()

    def missing() -> ToolEnvelope[str]:
        raise RuntimeFailure(
            ErrorPayload(
                code="CONTAINER_NOT_FOUND",
                message="Missing container.",
                remediation="Check name.",
                did_you_mean=["worker"],
            )
        )

    response = (await server._call(missing, 300)).structured_content
    assert response["error"]["did_you_mean"] == ["worker"]
    assert response["ok"] is False

    def success() -> ToolEnvelope[str]:
        return ToolEnvelope[str](ok=True, data="sample", meta=ResponseMeta(estimated_tokens=0))

    assert (await server._call(success, 300)).structured_content["data"] == "sample"
    zh_err = await server._call(crash, 300, language="zh")
    assert "诊断失败" in zh_err.structured_content["error"]["message"]


async def test_schema_validation_reports_safe_field_names_without_echoing_values() -> None:
    reply = await server.mcp.call_tool(
        "diagnose_logs",
        {"container": "demo", "tail_scan_limit": 1, "secret_extra_arg": "canary-value"},
    )
    assert isinstance(reply, CallToolResult)
    envelope = reply.structured_content
    assert isinstance(envelope, dict)
    wire = json.dumps(envelope)
    assert envelope["ok"] is False and envelope["error"]["code"] == "INVALID_ARGUMENT"
    assert envelope["error"]["details"] == {"invalid_fields": ["tail_scan_limit"]}
    assert "canary-value" not in wire and "secret_extra_arg" not in wire


def test_error_budget_covers_full_envelope() -> None:
    result = server._failure(
        ErrorPayload(
            code="RUNTIME_UNREACHABLE",
            message="Offline",
            remediation="Start engine",
            details={"tried_endpoints": ["x" * 2000]},
        ),
        300,
    )
    assert result.meta.truncation.is_truncated
    assert result.meta.estimated_tokens == estimate_tokens(result.model_dump_json()) <= 300


async def test_lifespan_lazy_and_closes_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[object] = []

    class Manager:
        def __init__(self, settings: Settings) -> None:
            seen.append(settings)

        def close(self) -> None:
            seen.append("closed")

    monkeypatch.setattr(server, "RuntimeManager", Manager)
    async with server.app_lifespan(server.mcp) as context:
        assert seen == [context.settings]
    assert seen == [context.settings, "closed"]


async def test_stdio_stays_silent_then_emits_only_protocol_frames() -> None:
    # Invalid environment triggers a startup warning after imports. Seeing it is
    # a positive readiness signal before we check both channels and send a request.
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "docklens_mcp",
        env={**os.environ, "DOCKLENS_TIMEOUT_SEC": "invalid-test-setting"},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    assert proc.stdout and proc.stdin and proc.stderr
    stdout, stdin, stderr = proc.stdout, proc.stdin, proc.stderr

    async def send(frame: dict[str, object]) -> None:
        stdin.write(json.dumps({"jsonrpc": "2.0", **frame}).encode() + b"\n")
        await stdin.drain()

    async def reply(identifier: int) -> dict[str, Any]:
        raw = await asyncio.wait_for(stdout.readline(), timeout=10)
        parsed: dict[str, Any] = json.loads(raw)
        assert parsed["jsonrpc"] == "2.0" and parsed["id"] == identifier
        result = parsed["result"]
        assert isinstance(result, dict)
        return result

    try:
        await asyncio.wait_for(stderr.readuntil(b"Invalid DOCKLENS_TIMEOUT_SEC"), timeout=15)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(stdout.read(1), timeout=0.12)
        await send(
            {
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": LATEST_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "contract-test", "version": "1"},
                },
            }
        )
        assert (await reply(1))["serverInfo"]["version"] == __version__
        await send({"method": "notifications/initialized"})
        await send({"id": 2, "method": "tools/list", "params": {}})
        tools = (await reply(2))["tools"]
        assert {t["name"] for t in tools} == TOOLS
        for tool in tools:
            assert {key: tool["annotations"][key] for key in HINTS} == HINTS
        # Deterministic business errors before any Docker connection, over actual stdio.
        calls = [
            ("diagnose_logs", {"container": "test", "since": "never"}),
            ("fetch_log_slice", {"container": "test", "around_timestamp": "bad"}),
            ("analyze_network_ports", {"port_range": "99999-0"}),
        ]
        for identifier, (name, args) in enumerate(calls, 3):
            await send(
                {
                    "id": identifier,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": args},
                }
            )
            result = await reply(identifier)
            envelope = result["structuredContent"]
            encoded = result["content"][0]["text"]
            assert json.loads(encoded) == envelope
            assert envelope["meta"]["estimated_tokens"] == estimate_tokens(encoded)
            assert envelope["ok"] is False and envelope["error"]["code"] == "INVALID_ARGUMENT"
        stdin.close()
        assert await asyncio.wait_for(proc.wait(), timeout=10) == 0
        assert await stdout.read() == b""
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


def test_read_only_surface_and_layer_dependencies() -> None:
    queries = {
        "list_containers_raw",
        "inspect_container_raw",
        "fetch_logs_raw",
        "snapshot_stats_raw",
        "list_networks_raw",
        "runtime_endpoint",
    }
    manager = RuntimeManager(Settings())
    try:
        for facade in (ReadOnlyDockerFacade, type(manager.facade)):
            assert {name for name in vars(facade) if not name.startswith("_")} == queries
    finally:
        manager.close()
    root = Path(server.__file__).parent
    for path in root.rglob("*.py"):
        layer = path.relative_to(root).parts[0]
        modules: set[str] = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                modules.update(alias.name for alias in node.names)
            if isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module)
        if layer != "runtime":
            assert all(mod.split(".")[0] != "docker" for mod in modules), path
        if layer == "pipeline":
            assert all(
                mod.split(".")[0] in sys.stdlib_module_names
                or mod == "docklens_mcp.schemas"
                or mod.startswith("docklens_mcp.pipeline.")
                for mod in modules
            ), path
