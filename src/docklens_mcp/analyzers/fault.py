"""Interpret one Engine inspect object and an optional one-shot stats snapshot."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from docklens_mcp.analyzers import (
    abnormal,
    clean,
    compose_label,
    container_name,
    exit_code,
    health_status,
    pack,
)
from docklens_mcp.config import Settings
from docklens_mcp.i18n import translate
from docklens_mcp.pipeline.parser import split_timestamp, utc_millis
from docklens_mcp.pipeline.sanitizer import sanitize_env
from docklens_mcp.runtime.facade import ReadOnlyDockerFacade, _consistent_read
from docklens_mcp.schemas import (
    ContainerFaultData,
    EnvEntry,
    HealthCheckEntry,
    InvalidArgument,
    MountSummary,
    ResourceLimits,
    RuntimeStatsSnapshot,
    ToolEnvelope,
)

_MIB = 1024**2
_EXIT_REASONS = {
    0: "Clean exit (0)",
    1: "Application general error (1)",
    125: "Container daemon/run command failed (125)",
    126: "Container command cannot be invoked / permission or format issue (126)",
    127: "Container command not found (127)",
    130: "Terminated by SIGINT / Ctrl-C (130)",
    139: "Segmentation fault (SIGSEGV / 139)",
    143: "Gracefully terminated by SIGTERM (143)",
}
_PRIORITY_KEYS = ("HOST", "PORT", "URL", "ENV", "MODE", "DEBUG", "LOG", "DB", "REDIS", "PROXY")


def _reason(code: int | None, oom: bool, language: str) -> str | None:
    if code is None:
        return None
    if code == 137:
        return translate(
            language,
            "Killed by Linux OOM killer (SIGKILL / 137)"
            if oom
            else "Forcefully killed by external SIGKILL (137)",
        )
    return translate(language, _EXIT_REASONS.get(code, "Non-zero exit code ({code})"), code=code)


def _time(value: object) -> str | None:
    if not isinstance(value, str) or value.startswith("0001-01-01T00:00:00"):
        return None
    stamp, _ = split_timestamp(value + " ")
    return utc_millis(stamp) if stamp is not None else None


def _snapshot(raw: dict[str, Any]) -> RuntimeStatsSnapshot:
    cpu, previous = raw.get("cpu_stats") or {}, raw.get("precpu_stats") or {}
    usage = cpu.get("cpu_usage") or {}
    previous_usage = previous.get("cpu_usage") or {}
    cpu_delta = usage.get("total_usage", 0) - previous_usage.get("total_usage", 0)
    system_delta = cpu.get("system_cpu_usage", 0) - previous.get("system_cpu_usage", 0)
    cpus = cpu.get("online_cpus") or len(usage.get("percpu_usage") or [])
    # A one-shot Engine response can legitimately have no prior counter.
    has_baseline = "total_usage" in previous_usage and "system_cpu_usage" in previous
    percent = (
        cpu_delta / system_delta * cpus * 100.0
        if has_baseline and cpu_delta >= 0 and system_delta > 0
        else 0.0
    )
    memory = raw.get("memory_stats") or {}
    used, limit = memory.get("usage", 0), memory.get("limit") or 0
    return RuntimeStatsSnapshot(
        cpu_percent=percent,
        memory_usage_mb=used / _MIB,
        memory_limit_mb=limit / _MIB if limit else None,
        memory_percent=100.0 * used / limit if limit else None,
        pids_current=(raw.get("pids_stats") or {}).get("current"),
    )


def _limits(host: dict[str, Any]) -> ResourceLimits:
    nano, quota, period = (
        host.get("NanoCpus") or 0,
        host.get("CpuQuota") or 0,
        host.get("CpuPeriod") or 100000,
    )
    cpu = nano / 1e9 if nano > 0 else None
    if cpu is None and quota > 0 and period > 0:
        cpu = quota / period
    memory, pids = host.get("Memory") or 0, host.get("PidsLimit") or 0
    return ResourceLimits(
        memory_limit_mb=memory / _MIB if memory > 0 else None,
        cpu_limit_cores=cpu,
        pids_limit=pids if pids > 0 else None,
    )


@_consistent_read
def inspect_container_fault(
    facade: ReadOnlyDockerFacade,
    settings: Settings,
    container: str,
    include_env: bool = True,
    include_stats: bool = False,
) -> ToolEnvelope[ContainerFaultData]:
    if not container.strip():
        raise InvalidArgument("Supply a container name or short ID.")
    raw = facade.inspect_container_raw(container)
    state, config, host = (
        raw.get("State") or {},
        raw.get("Config") or {},
        raw.get("HostConfig") or {},
    )
    labels = config.get("Labels") or {}
    project, service = compose_label(labels, "project"), compose_label(labels, "service")
    code, oom = exit_code(state), bool(state.get("OOMKilled"))
    status = clean(state.get("Status"), settings)
    stats, note = None, None
    if include_stats:
        if status == "running":
            stats = _snapshot(facade.snapshot_stats_raw(str(raw.get("Id") or container)))
        else:
            note = translate(
                settings.language, "Container is not running; skipped live stats snapshot."
            )
    logs = (state.get("Health") or {}).get("Log") or []
    recent = [
        HealthCheckEntry(
            started_at=_time(log.get("Start")),
            exit_code=log.get("ExitCode", 0),
            output=clean(log.get("Output"), settings)[:300],
        )
        for log in logs[-3:]
    ]
    mounts = [
        MountSummary(
            type=clean(m.get("Type"), settings),
            source=clean(m.get("Source"), settings),
            destination=clean(m.get("Destination"), settings),
            read_only=not m.get("RW", True),
        )
        for m in raw.get("Mounts") or []
    ]
    env: list[EnvEntry] = []
    if include_env:
        for item in config.get("Env") or []:
            key, _, value = item.partition("=")
            entry = sanitize_env(key, value, settings.extra_redact_keys)
            entry.key = clean(key, settings)
            env.append(entry)
        if len(env) > 40:
            env.sort(
                key=lambda entry: (
                    not (entry.redacted or any(k in entry.key.upper() for k in _PRIORITY_KEYS))
                )
            )
    omitted = max(0, len(env) - 40) + max(0, len(logs) - 3)
    env = env[:40]
    core = ContainerFaultData(
        id=str(raw.get("Id", ""))[:12],
        name=clean(container_name(raw), settings),
        image=clean(config.get("Image") or raw.get("Image"), settings),
        compose_project=clean(project, settings) if project else None,
        compose_service=clean(service, settings) if service else None,
        state=status,
        is_abnormal=abnormal(state),
        exit_code=code,
        exit_reason=_reason(code, oom, settings.language),
        oom_killed=oom,
        restart_count=raw.get("RestartCount", 0),
        restart_policy=clean((host.get("RestartPolicy") or {}).get("Name"), settings) or None,
        started_at=_time(state.get("StartedAt")),
        finished_at=_time(state.get("FinishedAt")),
        health=health_status(state),
        recent_health_logs=[],
        resource_limits=_limits(host),
        stats=stats,
        stats_note=note,
        mounts=[],
        env=[],
    )

    def build(count: int) -> ContainerFaultData:
        logs_kept = min(len(recent), count)
        mounts_kept = min(len(mounts), count - logs_kept)
        return core.model_copy(
            update={
                "recent_health_logs": recent[len(recent) - logs_kept :],
                "mounts": mounts[:mounts_kept],
                "env": env[: count - logs_kept - mounts_kept],
            }
        )

    def minimum() -> Iterator[ContainerFaultData]:
        # Keep the fault flags and identity when very long labels alone exhaust the budget.
        reduced = core.model_copy(
            update={
                "name": core.name[:12],
                "image": core.image[:12],
                "state": core.state[:16],
                "compose_project": None,
                "compose_service": None,
                "restart_policy": None,
                "stats": None,
            }
        )

        yield reduced
        # Keep the numeric code and OOM flag even if prose no longer fits.
        numeric_only = reduced.model_copy(update={"stats_note": None, "exit_reason": None})
        yield numeric_only
        # The minimum envelope still has a field for each detail. Release optional
        # timestamps before dropping required identifiers or diagnostic flags.
        yield numeric_only.model_copy(update={"started_at": None, "finished_at": None, "image": ""})

    return pack(
        build,
        len(recent) + len(mounts) + len(env),
        clean(facade.runtime_endpoint, settings),
        settings.default_token_budget,
        language=settings.language,
        previously_omitted=omitted,
        minimum=minimum,
    )
