"""Audit container network membership and declared host-port bindings."""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from itertools import groupby
from typing import Any

from docklens_mcp.analyzers import clean, compose_label, container_name, pack
from docklens_mcp.config import Settings
from docklens_mcp.i18n import translate
from docklens_mcp.runtime.facade import ReadOnlyDockerFacade
from docklens_mcp.schemas import (
    InvalidArgument,
    IsolationWarning,
    NetworkAuditData,
    NetworkMember,
    NetworkTopologyEntry,
    PortBindingEntry,
    PortCollision,
    ToolEnvelope,
)

_WILDCARDS = {"", "::", "0.0.0.0"}


def _range(value: str | None) -> tuple[int, int]:
    if value is None:
        return 1, 65535
    match = re.fullmatch(r"([0-9]{1,5})-([0-9]{1,5})", value)
    if match:
        low, high = map(int, match.groups())
        if 1 <= low <= high <= 65535:
            return low, high
    raise InvalidArgument('Use a port range such as "18000-18999" within 1-65535.')


def _port_rows(facade: ReadOnlyDockerFacade, raw: dict[str, Any]) -> Iterator[tuple[str, int, str]]:
    published = False
    for port in raw.get("Ports") or []:
        if port.get("PublicPort") and port.get("PrivatePort"):
            published = True
            yield (
                port.get("IP") or "",
                int(port["PublicPort"]),
                f"{port['PrivatePort']}/{port.get('Type') or 'tcp'}",
            )
    if not published and raw.get("State") != "running":
        # The Engine list endpoint drops published bindings for stopped containers.
        host = facade.inspect_container_raw(str(raw["Id"])).get("HostConfig") or {}
        for private, endpoints in (host.get("PortBindings") or {}).items():
            for endpoint in endpoints or []:
                if endpoint.get("HostPort"):
                    yield endpoint.get("HostIp") or "", int(endpoint["HostPort"]), private


def _colliding(group: list[PortBindingEntry]) -> list[PortBindingEntry]:
    names = {b.container_name for b in group}
    if len(names) < 2:
        return []
    wildcards = {b.container_name for b in group if b.host_ip in _WILDCARDS}
    names_by_ip: defaultdict[str, set[str]] = defaultdict(set)
    for b in group:
        names_by_ip[b.host_ip].add(b.container_name)
    return [
        b for b in group if b.host_ip in _WILDCARDS or len(names_by_ip[b.host_ip] | wildcards) > 1
    ]


def _ports_key(binding: PortBindingEntry) -> tuple[int, str]:
    return binding.host_port, binding.container_port.rpartition("/")[2]


def _collisions(bindings: list[PortBindingEntry], language: str) -> list[PortCollision]:
    result: list[PortCollision] = []
    for (port, proto), grouped in groupby(sorted(bindings, key=_ports_key), _ports_key):
        conflicting = _colliding(list(grouped))
        if conflicting:
            result.append(
                PortCollision(
                    host_port=port,
                    protocol=proto,
                    bindings=conflicting,
                    reason=translate(
                        language, "Host addresses overlap for this port and protocol."
                    ),
                )
            )
    return result


def _isolation(
    projects: dict[str, list[tuple[str, set[str]]]], language: str
) -> list[IsolationWarning]:
    result: list[IsolationWarning] = []
    for project, group in sorted(projects.items()):
        if any(names - {"bridge", "host", "none"} for _, names in group):
            for name, networks in sorted(group):
                if networks == {"bridge"}:
                    result.append(
                        IsolationWarning(
                            compose_project=project,
                            container_name=name,
                            message=translate(
                                language,
                                "Default bridge lacks container-name DNS for peers on this "
                                "project's user-defined network.",
                            ),
                        )
                    )
    return result


def analyze_network_ports(
    facade: ReadOnlyDockerFacade,
    settings: Settings,
    project_prefix: str | None = None,
    port_range: str | None = None,
) -> ToolEnvelope[NetworkAuditData]:
    low, high = _range(port_range)
    members: defaultdict[str, list[NetworkMember]] = defaultdict(list)
    groups: defaultdict[str, list[tuple[str, set[str]]]] = defaultdict(list)
    bindings: list[PortBindingEntry] = []
    for raw in facade.list_containers_raw(all_containers=True):
        project = compose_label(raw.get("Labels") or {}, "project")
        if project_prefix is not None and not (project or "_standalone").startswith(project_prefix):
            continue
        name = clean(container_name(raw), settings)
        project = clean(project, settings) if project else None
        endpoints = (raw.get("NetworkSettings") or {}).get("Networks") or {}
        for network, endpoint in endpoints.items():
            endpoint = endpoint or {}
            members[network].append(
                NetworkMember(
                    container_name=name,
                    compose_project=project,
                    ipv4=clean(endpoint.get("IPAddress"), settings) or None,
                    aliases=sorted(
                        clean(alias, settings) for alias in endpoint.get("Aliases") or [] if alias
                    ),
                )
            )
        state = clean(raw.get("State"), settings)
        if state == "running" and project:
            groups[project].append((name, set(endpoints)))
        for ip, port, private in _port_rows(facade, raw):
            if low <= port <= high:
                bindings.append(
                    PortBindingEntry(
                        container_name=name,
                        compose_project=project,
                        container_state=state,
                        host_ip=clean(ip, settings),
                        host_port=port,
                        container_port=clean(private, settings),
                    )
                )
    networks = []
    raw_networks = {n["Name"]: n for n in facade.list_networks_raw() if n.get("Name")}
    relevant: Iterable[str] = (
        members if project_prefix is not None else raw_networks.keys() | members.keys()
    )
    for net in sorted(relevant):
        item = raw_networks.get(net, {})
        subnets = (item.get("IPAM") or {}).get("Config") or []
        subnet = next((v["Subnet"] for v in subnets if v.get("Subnet")), None)
        networks.append(
            NetworkTopologyEntry(
                network_name=clean(net, settings),
                driver=clean(item.get("Driver"), settings),
                subnet=clean(subnet, settings) if subnet else None,
                members=sorted(members[net], key=lambda m: m.container_name),
            )
        )
    bindings.sort(key=lambda b: (_ports_key(b), b.container_name, b.host_ip, b.container_port))
    collisions, warnings = (
        _collisions(bindings, settings.language),
        _isolation(groups, settings.language),
    )

    def build(count: int) -> NetworkAuditData:
        kept_collisions = min(count, len(collisions))
        kept_warnings = min(count - kept_collisions, len(warnings))
        kept_ports = min(count - kept_collisions - kept_warnings, len(bindings))
        return NetworkAuditData(
            port_range_filter=port_range,
            collisions=collisions[:kept_collisions],
            isolation_warnings=warnings[:kept_warnings],
            port_bindings=bindings[:kept_ports],
            networks=networks[: count - kept_collisions - kept_warnings - kept_ports],
        )

    total = len(bindings) + len(collisions) + len(warnings) + len(networks)
    return pack(
        build,
        total,
        clean(facade.runtime_endpoint, settings),
        settings.default_token_budget,
        language=settings.language,
    )
