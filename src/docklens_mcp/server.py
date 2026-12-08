"""Expose bounded, read-only Docker diagnostics over the MCP stdio transport."""

from __future__ import annotations

import logging
import signal
import sys
import traceback
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial
from typing import Annotated, Literal, TypeVar

import anyio
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

from docklens_mcp import __version__
from docklens_mcp.analyzers import fault, logs, network, overview, with_token_count
from docklens_mcp.config import Settings
from docklens_mcp.runtime.facade import RuntimeFailure
from docklens_mcp.runtime.manager import RuntimeManager
from docklens_mcp.schemas import (
    ContainerFaultData,
    ErrorPayload,
    InvalidArgument,
    LogDiagnosisData,
    LogSliceData,
    NetworkAuditData,
    ResponseMeta,
    StacksOverviewData,
    ToolEnvelope,
)

_LOG = logging.getLogger(__name__)
T = TypeVar("T")


@dataclass(frozen=True)
class AppContext:
    settings: Settings
    runtime: RuntimeManager


@asynccontextmanager
async def app_lifespan(_server: MCPServer[AppContext]) -> AsyncIterator[AppContext]:
    settings = Settings.from_env()
    logging.getLogger().setLevel(settings.log_level)
    manager = RuntimeManager(settings)
    try:
        yield AppContext(settings, manager)
    finally:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(manager.close)


mcp: MCPServer[AppContext] = MCPServer(
    name="docklens-mcp",
    version=__version__,
    instructions=(
        "Read-only local Docker and Compose diagnostics. Start with list_stacks_overview, "
        "then inspect_container_fault and diagnose_logs. Use fetch_log_slice for context."
    ),
    log_level="WARNING",
    lifespan=app_lifespan,
)


def _read_only(title: str) -> ToolAnnotations:
    return ToolAnnotations(
        title=title,
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )


def _failure(error: ErrorPayload, budget: int) -> ToolEnvelope[None]:
    result = with_token_count(
        ToolEnvelope[None](
            ok=False, error=error, meta=ResponseMeta(estimated_tokens=0, token_budget=budget)
        )
    )
    if result.meta.estimated_tokens > budget:
        count = len(error.did_you_mean) + len(error.details)
        result.error = error.model_copy(update={"did_you_mean": [], "details": {}})
        result.meta.truncation.is_truncated = True
        result.meta.truncation.omitted_items = count
        result = with_token_count(result)
    return result


async def _call(operation: Callable[[], ToolEnvelope[T]], budget: int) -> CallToolResult:
    try:
        envelope = await anyio.to_thread.run_sync(operation)
    except RuntimeFailure as exc:
        failed = _failure(exc.error, budget)
    except InvalidArgument as exc:
        failed = _failure(
            ErrorPayload(
                code="INVALID_ARGUMENT",
                message=str(exc),
                remediation="Check the input format and retry.",
            ),
            budget,
        )
    except Exception as exc:
        # Keep diagnostic frames on stderr. Exception messages may contain raw daemon output.
        kind = type(exc).__name__
        _LOG.error(
            "Diagnostic failed (%s)\n%s", kind, "".join(traceback.format_tb(exc.__traceback__))
        )
        failed = _failure(
            ErrorPayload(
                code="INTERNAL_ERROR",
                message=f"Diagnostic failed ({kind}).",
                remediation="Check the server stderr log.",
            ),
            budget,
        )
    else:
        return _wire(envelope)
    return _wire(failed)


def _wire(envelope: ToolEnvelope[T]) -> CallToolResult:
    # Both MCP representations carry the same compact envelope. Avoid SDK pretty-print expansion.
    return CallToolResult(
        content=[TextContent(type="text", text=envelope.model_dump_json())],
        structured_content=envelope.model_dump(mode="json"),
    )


@mcp.tool(annotations=_read_only("Docker stack overview"))
async def list_stacks_overview(
    ctx: Context[AppContext],
    project_prefix: str | None = None,
    only_abnormal: bool = False,
) -> Annotated[CallToolResult, ToolEnvelope[StacksOverviewData]]:
    """Group containers by Compose project, highlighting failed and unhealthy services."""
    app = ctx.request_context.lifespan_context
    return await _call(
        partial(
            overview.list_stacks_overview,
            app.runtime.facade,
            app.settings,
            project_prefix=project_prefix,
            only_abnormal=only_abnormal,
        ),
        600,
    )


@mcp.tool(annotations=_read_only("Inspect container fault"))
async def inspect_container_fault(
    ctx: Context[AppContext],
    container: Annotated[str, Field(description="Container name or short ID.")],
    include_env: bool = True,
    include_stats: bool = False,
) -> Annotated[CallToolResult, ToolEnvelope[ContainerFaultData]]:
    """Explain exit status, limits, health checks, mounts, and sanitized environment."""
    app = ctx.request_context.lifespan_context
    return await _call(
        partial(
            fault.inspect_container_fault,
            app.runtime.facade,
            app.settings,
            container=container,
            include_env=include_env,
            include_stats=include_stats,
        ),
        app.settings.default_token_budget,
    )


@mcp.tool(annotations=_read_only("Diagnose container logs"))
async def diagnose_logs(
    ctx: Context[AppContext],
    container: Annotated[str, Field(description="Container name or short ID.")],
    since: Annotated[str, Field(description="Relative duration such as 15m, or RFC3339.")] = "15m",
    tail_scan_limit: Annotated[int, Field(ge=100, le=20000)] = 2000,
    min_level: Literal["debug", "info", "warn", "error"] = "warn",
    token_budget: Annotated[int | None, Field(ge=300, le=4000)] = None,
) -> Annotated[CallToolResult, ToolEnvelope[LogDiagnosisData]]:
    """Cluster and redact a bounded log window, retaining early causes and frequent failures."""
    app = ctx.request_context.lifespan_context
    return await _call(
        partial(
            logs.diagnose_logs,
            app.runtime.facade,
            app.settings,
            container=container,
            since=since,
            tail_scan_limit=tail_scan_limit,
            min_level=min_level,
            token_budget=token_budget,
        ),
        token_budget or app.settings.default_token_budget,
    )


@mcp.tool(annotations=_read_only("Fetch log slice"))
async def fetch_log_slice(
    ctx: Context[AppContext],
    container: Annotated[str, Field(description="Container name or short ID.")],
    around_timestamp: str | None = None,
    keyword: str | None = None,
    before_lines: Annotated[int, Field(ge=0, le=100)] = 20,
    after_lines: Annotated[int, Field(ge=0, le=100)] = 30,
) -> Annotated[CallToolResult, ToolEnvelope[LogSliceData]]:
    """Read sanitized context around a timestamp, latest literal match, or the log tail."""
    app = ctx.request_context.lifespan_context
    return await _call(
        partial(
            logs.fetch_log_slice,
            app.runtime.facade,
            app.settings,
            container=container,
            around_timestamp=around_timestamp,
            keyword=keyword,
            before_lines=before_lines,
            after_lines=after_lines,
        ),
        1600,
    )


@mcp.tool(annotations=_read_only("Analyze network ports"))
async def analyze_network_ports(
    ctx: Context[AppContext],
    project_prefix: str | None = None,
    port_range: Annotated[
        str | None, Field(description="Inclusive host port range, e.g. 18000-18999.")
    ] = None,
) -> Annotated[CallToolResult, ToolEnvelope[NetworkAuditData]]:
    """Find overlapping Docker port declarations and isolated Compose network members."""
    app = ctx.request_context.lifespan_context
    return await _call(
        partial(
            network.analyze_network_ports,
            app.runtime.facade,
            app.settings,
            project_prefix=project_prefix,
            port_range=port_range,
        ),
        app.settings.default_token_budget,
    )


async def _serve() -> None:
    if sys.platform == "win32":
        await mcp.run_stdio_async()
        return
    async with anyio.create_task_group() as tasks:

        async def watch_termination() -> None:
            with anyio.open_signal_receiver(signal.SIGTERM) as signals:
                async for _ in signals:
                    tasks.cancel_scope.cancel()
                    break

        tasks.start_soon(watch_termination)
        try:
            await mcp.run_stdio_async()
        finally:
            tasks.cancel_scope.cancel()


def run() -> None:
    anyio.run(_serve)
