"""Group filtered container snapshots by Compose project and surface faults first."""

from collections import Counter
from typing import Literal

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
from docklens_mcp.runtime.facade import ReadOnlyDockerFacade, RuntimeFailure, _consistent_read
from docklens_mcp.schemas import (
    ContainerBrief,
    HealthStatus,
    StackGroup,
    StacksOverviewData,
    ToolEnvelope,
)


def _running_health(status: object) -> Literal["healthy", "starting", "none"] | None:
    """Recognize Docker's running summary. Inspect ambiguous or abnormal rows."""
    if not isinstance(status, str) or not status.startswith("Up ") or "unhealthy" in status.lower():
        return None
    if "(" not in status:
        return "none"
    marker = status[status.index("(") :]
    if marker == "(healthy)":
        return "healthy"
    if marker in {"(health: starting)", "(starting)"}:
        return "starting"
    return None


@_consistent_read
def list_stacks_overview(
    facade: ReadOnlyDockerFacade,
    settings: Settings,
    project_prefix: str | None = None,
    only_abnormal: bool = False,
) -> ToolEnvelope[StacksOverviewData]:
    rows: list[tuple[str, ContainerBrief]] = []
    totals: Counter[str] = Counter()
    abnormal_counts: Counter[str] = Counter()
    for raw in facade.list_containers_raw(all_containers=True):
        labels = raw.get("Labels") or {}
        project = compose_label(labels, "project") or "_standalone"
        if project_prefix is not None and not project.startswith(project_prefix):
            continue
        ident = str(raw["Id"])
        status = raw.get("State")
        summary_health = _running_health(raw.get("Status")) if status == "running" else None
        health: HealthStatus
        if summary_health is not None:
            health = summary_health
            unhealthy = False
            code = oom = restarts = None
        else:
            try:
                inspect = facade.inspect_container_raw(ident)
            except RuntimeFailure as exc:
                if exc.error.code == "CONTAINER_NOT_FOUND":
                    continue
                raise
            state = inspect.get("State") or {}
            status = state.get("Status") or status
            health = health_status(state)
            unhealthy = abnormal(state)
            code = exit_code(state)
            oom = state.get("OOMKilled")
            restarts = inspect.get("RestartCount")
        project = clean(project, settings)
        totals[project] += 1
        abnormal_counts[project] += int(unhealthy)
        if only_abnormal and not unhealthy:
            continue
        service = compose_label(labels, "service")
        ports = [
            clean(
                f"{p.get('IP') or '0.0.0.0'}:{p['PublicPort']}->"
                f"{p['PrivatePort']}/{p.get('Type', 'tcp')}",
                settings,
            )
            for p in raw.get("Ports") or []
            if p.get("PublicPort") and p.get("PrivatePort")
        ]
        brief = ContainerBrief(
            id=ident[:12],
            name=clean(container_name(raw), settings),
            service=clean(service, settings) if service else None,
            image=clean(raw.get("Image"), settings),
            state=clean(status, settings),
            status_text=clean(raw.get("Status"), settings),
            exit_code=code,
            oom_killed=oom,
            restart_count=restarts,
            health=health,
            is_abnormal=unhealthy,
            ports=sorted(ports),
        )
        rows.append((project, brief))
    rows.sort(key=lambda item: (not item[1].is_abnormal, item[0], item[1].name, item[1].id))
    first_fault = next((c for _, c in rows if c.is_abnormal), None)
    hint_template = "Call inspect_container_fault and diagnose_logs for {container} in parallel."
    hint = (
        translate(settings.language, hint_template, container=first_fault.name[:80])
        if first_fault
        else None
    )

    compact = False

    def build(count: int) -> StacksOverviewData:
        groups: dict[str, StackGroup] = {}
        for project, brief in rows[:count]:
            if project not in groups:
                groups[project] = StackGroup(
                    project=project[:24] if compact else project,
                    total_count=totals[project],
                    abnormal_count=abnormal_counts[project],
                    containers=[],
                )
            if compact and brief.is_abnormal:
                # All diagnostic flags and the short ID survive this projection.
                brief = brief.model_copy(
                    update={
                        "name": brief.name[:24],
                        "image": brief.image[:24],
                        "service": None,
                        "status_text": "",
                        "ports": [],
                    }
                )
            groups[project].containers.append(brief)
        return StacksOverviewData(
            total_containers=totals.total(),
            abnormal_containers=abnormal_counts.total(),
            stacks=[groups[name] for name in sorted(groups)],
        )

    endpoint = clean(facade.runtime_endpoint, settings)
    result = pack(build, len(rows), endpoint, 600, language=settings.language, hint=hint)
    retained = len(rows) - result.meta.truncation.omitted_items
    if first_fault is None or retained >= abnormal_counts.total():
        return result

    # Large port lists and labels may crowd an incident out even after all normal
    # rows have been removed. Pack abbreviated abnormal rows before any normal row.
    compact = True
    return pack(
        build,
        len(rows),
        endpoint if len(endpoint) <= 80 else None,
        600,
        language=settings.language,
        hint=translate(settings.language, hint_template, container=first_fault.id),
        detail_note=translate(
            settings.language,
            "Abnormal details shortened. Inspect by ID. omitted_items counts containers.",
        ),
    )
