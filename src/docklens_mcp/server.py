"""Expose bounded, read-only Docker diagnostics over the MCP stdio transport."""

from __future__ import annotations

import logging
import signal
import sys
import traceback
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from functools import partial
from typing import Annotated, Any, Literal, TypeVar

import anyio
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.types import CallToolResult, InputRequiredResult, TextContent, ToolAnnotations
from pydantic import Field, ValidationError

from docklens_mcp import __version__
from docklens_mcp.analyzers import fault, logs, network, overview, with_token_count
from docklens_mcp.config import Settings
from docklens_mcp.i18n import translate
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
Fn = TypeVar("Fn", bound=Callable[..., Any])
_SETTINGS = Settings.from_env()


def _t(english: str, **values: str | int) -> str:
    return translate(_SETTINGS.language, english, **values)


@dataclass(frozen=True)
class AppContext:
    settings: Settings
    runtime: RuntimeManager


@asynccontextmanager
async def app_lifespan(_server: MCPServer[AppContext]) -> AsyncIterator[AppContext]:
    settings = _SETTINGS
    logging.getLogger().setLevel(settings.log_level)
    manager = RuntimeManager(settings)
    try:
        yield AppContext(settings, manager)
    finally:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(manager.close)


class DiagnosticServer(MCPServer[AppContext]):
    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[AppContext] | None = None
    ) -> CallToolResult | InputRequiredResult:
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            # The SDK validates before the handler; avoid echoing a rejected argument's value.
            if isinstance(exc, UnexpectedToolError) or not isinstance(
                exc.__cause__, ValidationError
            ):
                raise
            language = _SETTINGS.language
            if context is not None:
                with suppress(AttributeError, LookupError, ValueError):
                    language = context.request_context.lifespan_context.settings.language
            tool = next((item for item in await self.list_tools() if item.name == name), None)
            known = set(tool.input_schema.get("properties", {})) if tool else set()
            invalid_fields = list(
                dict.fromkeys(
                    field
                    for err in exc.__cause__.errors(
                        include_input=False, include_context=False, include_url=False
                    )
                    if err.get("loc") and (field := str(err["loc"][0])) in known
                )
            )
            details: dict[str, object] = (
                {"invalid_fields": invalid_fields} if invalid_fields else {}
            )
            error = ErrorPayload(
                code="INVALID_ARGUMENT",
                message=translate(
                    language,
                    "Invalid arguments for {tool}. Check the tool input schema.",
                    tool=name,
                ),
                remediation=translate(language, "Check the input format and retry."),
                details=details,
            )
            return _wire(_failure(error, 300))


mcp = DiagnosticServer(
    name="docklens-mcp",
    version=__version__,
    instructions=_t(
        "Read-only local Docker and Compose diagnostics. Start with list_stacks_overview, "
        "then inspect_container_fault and diagnose_logs. Use fetch_log_slice for context."
    ),
    log_level="WARNING",
    lifespan=app_lifespan,
)


def _tool(title: str, summary: str, guidance: str) -> Callable[[Fn], Fn]:
    # Tool descriptions are wire data. Python -OO strips function docstrings.
    annotations = ToolAnnotations(
        title=_t(title),
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )

    description = f"{_t(summary)} {_t(guidance)}"
    return mcp.tool(description=description, annotations=annotations)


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


async def _call(
    operation: Callable[[], ToolEnvelope[T]],
    budget: int,
    *,
    language: str | None = None,
) -> CallToolResult:
    lang = _SETTINGS.language if language is None else language
    try:
        envelope = await anyio.to_thread.run_sync(operation)
    except RuntimeFailure as exc:
        error = exc.error.model_copy(
            update={
                "message": translate(lang, exc.error.message),
                "remediation": translate(lang, exc.error.remediation),
            }
        )
        failed = _failure(error, budget)
    except InvalidArgument as exc:
        failed = _failure(
            ErrorPayload(
                code="INVALID_ARGUMENT",
                message=translate(lang, str(exc)),
                remediation=translate(lang, "Check the input format and retry."),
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
                message=translate(lang, "Diagnostic failed ({kind}).", kind=kind),
                remediation=translate(lang, "Check the server stderr log."),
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


@_tool(
    "Docker stack overview",
    "Group containers by Compose project, highlighting failed and unhealthy services.",
    "Start here when the failing service is unknown; with a known name, call "
    "inspect_container_fault directly. Unlabelled containers fall under _standalone, which "
    "project_prefix can also match. Stacks are sorted by project name, so find failures "
    "through is_abnormal or only_abnormal rather than position. When rows are trimmed to the "
    "600-token budget, abnormal rows are kept first and all totals stay exact. Healthy "
    "running rows leave exit_code, oom_killed and restart_count null until inspected.",
)
async def list_stacks_overview(
    ctx: Context[AppContext],
    project_prefix: Annotated[
        str | None,
        Field(
            description=_t("Case-sensitive prefix of the Compose project name."), examples=["shop"]
        ),
    ] = None,
    only_abnormal: Annotated[
        bool,
        Field(
            description=_t("Show only abnormal containers while retaining totals."), examples=[True]
        ),
    ] = False,
) -> Annotated[CallToolResult, ToolEnvelope[StacksOverviewData]]:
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
        language=app.settings.language,
    )


@_tool(
    "Inspect container fault",
    "Explain exit status, limits, health checks, mounts, and sanitized environment.",
    "Use after the overview, or with a known name, to explain a crash, OOM kill, restart loop "
    "or failing health check. For errors written by the application, call diagnose_logs "
    "instead. It reports current health and up to three recent probe results. include_env "
    "adds up to 40 entries with recognized secrets masked; ordinary values stay visible. "
    "include_stats requests one CPU, memory and PID-count snapshot from a running container. "
    "To fit the configured token budget, env entries, mounts, probe results and then stats "
    "are dropped in that order. An unknown name returns CONTAINER_NOT_FOUND, with close "
    "matches when any exist.",
)
async def inspect_container_fault(
    ctx: Context[AppContext],
    container: Annotated[
        str, Field(description=_t("Container name or short ID."), examples=["shop-api-1"])
    ],
    include_env: Annotated[
        bool,
        Field(
            description=_t(
                "Include up to 40 environment entries. Only recognized secrets are masked. "
                "Ordinary values remain visible."
            ),
            examples=[False],
        ),
    ] = True,
    include_stats: Annotated[
        bool,
        Field(
            description=_t("Sample CPU, memory and PIDs once for a running container."),
            examples=[True],
        ),
    ] = False,
) -> Annotated[CallToolResult, ToolEnvelope[ContainerFaultData]]:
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
        language=app.settings.language,
    )


@_tool(
    "Diagnose container logs",
    "Cluster and redact a bounded log window, retaining early causes and frequent failures.",
    "Use for repeated failures in one container; to read the surrounding lines, use "
    "fetch_log_slice instead. It scans at most tail_scan_limit recent lines from since "
    "onward, so widen both for older incidents; since is applied at whole-second precision. "
    "At the default warn level, a nonempty window holding only info or debug lines returns "
    "recent routine clusters and a hint; an empty window returns neither. Clusters give "
    "counts, redacted samples and first_seen; pass first_seen to fetch_log_slice as "
    "around_timestamp. Raise token_budget when meta.truncation reports omitted clusters.",
)
async def diagnose_logs(
    ctx: Context[AppContext],
    container: Annotated[
        str, Field(description=_t("Container name or short ID."), examples=["shop-api-1"])
    ],
    since: Annotated[
        str,
        Field(
            description=_t("Relative duration such as 15m, or RFC3339."),
            examples=["15m", "2026-12-08T10:00:00Z"],
        ),
    ] = "15m",
    tail_scan_limit: Annotated[
        int,
        Field(
            ge=100,
            le=20000,
            description=_t(
                "Maximum number of recent physical log lines to scan before clustering."
            ),
            examples=[500],
        ),
    ] = 2000,
    min_level: Annotated[
        Literal["debug", "info", "warn", "error"],
        Field(
            description=_t("Minimum severity for returned clusters. Error includes fatal events."),
            examples=["error"],
        ),
    ] = "warn",
    token_budget: Annotated[
        int | None,
        Field(
            ge=300,
            le=4000,
            description=_t(
                "Estimated token limit for the entire response. Omit to use the configured budget."
            ),
            examples=[800],
        ),
    ] = None,
) -> Annotated[CallToolResult, ToolEnvelope[LogDiagnosisData]]:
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
        language=app.settings.language,
    )


@_tool(
    "Fetch log slice",
    "Read sanitized log excerpts around a timestamp, a keyword match, or the log tail.",
    "Use after diagnose_logs to read the lines around a cluster; for an unexplained failure, "
    "start with diagnose_logs. Recognized secrets are masked, terminal overwrites keep their "
    "final text and an oversized line may be shortened. around_timestamp wins and searches 60 "
    "s, then 300 s, either side; an added keyword moves the anchor to the nearest match "
    "within 200 lines, else the anchor stays on the timestamp. A keyword alone scans the last "
    "5,000 lines; occurrence picks the first or latest match. With neither, it reads up to "
    "max(1, before_lines + after_lines) lines from the end. The result can be empty. since "
    "bounds every mode. Output stays within 1,600 tokens, keeping lines nearest the anchor. "
    "anchor_matched means an anchor line was found, not that the keyword matched.",
)
async def fetch_log_slice(
    ctx: Context[AppContext],
    container: Annotated[
        str, Field(description=_t("Container name or short ID."), examples=["shop-api-1"])
    ],
    around_timestamp: Annotated[
        str | None,
        Field(
            description=_t(
                "RFC3339 timestamp to center the window, such as a cluster's first_seen."
            ),
            examples=["2026-12-08T10:02:11Z"],
        ),
    ] = None,
    keyword: Annotated[
        str | None,
        Field(
            description=_t("Case-insensitive literal text to locate in redacted logs."),
            examples=["MemoryError"],
        ),
    ] = None,
    before_lines: Annotated[
        int,
        Field(
            ge=0, le=100, description=_t("Number of context lines before the anchor."), examples=[5]
        ),
    ] = 20,
    after_lines: Annotated[
        int,
        Field(
            ge=0, le=100, description=_t("Number of context lines after the anchor."), examples=[10]
        ),
    ] = 30,
    since: Annotated[
        str | None,
        Field(
            description=_t(
                "Lower time bound for every selection mode. "
                "Use a duration such as 15m or an RFC3339 timestamp."
            ),
            examples=["2h"],
        ),
    ] = None,
    occurrence: Annotated[
        Literal["first", "latest"],
        Field(
            description=_t(
                "Select the first or latest match in the scanned window when using a keyword alone."
            ),
            examples=["first"],
        ),
    ] = "latest",
) -> Annotated[CallToolResult, ToolEnvelope[LogSliceData]]:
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
            since=since,
            occurrence=occurrence,
        ),
        1600,
        language=app.settings.language,
    )


@_tool(
    "Analyze network ports",
    "Find overlapping Docker port declarations and isolated Compose network members.",
    "Use for port-already-allocated errors or a service that cannot reach a peer by name; for "
    "crashes, use inspect_container_fault. Bindings include declarations on stopped "
    "containers. project_prefix filters containers before collision checks, so omit it to "
    "catch clashes across projects; write one port as 8080-8080. Isolation warnings flag "
    "running Compose containers left on the default bridge while peers share a custom "
    "network. Docker cannot see host processes, so an empty collision list does not clear "
    "them.",
)
async def analyze_network_ports(
    ctx: Context[AppContext],
    project_prefix: Annotated[
        str | None,
        Field(
            description=_t("Case-sensitive prefix of the Compose project name."), examples=["shop"]
        ),
    ] = None,
    port_range: Annotated[
        str | None,
        Field(
            description=_t("Inclusive host port range, e.g. 18000-18999."), examples=["8080-8080"]
        ),
    ] = None,
) -> Annotated[CallToolResult, ToolEnvelope[NetworkAuditData]]:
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
        language=app.settings.language,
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
