"""Audit container network membership and declared host-port bindings."""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from ipaddress import ip_address
from itertools import groupby
from typing import Any, NamedTuple

from docklens_mcp.analyzers import clean, compose_label, container_name, pack
from docklens_mcp.config import Settings
from docklens_mcp.i18n import translate
from docklens_mcp.runtime.facade import ReadOnlyDockerFacade, RuntimeFailure, _consistent_read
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

_PORT_SPAN = re.compile(r"([0-9]{1,5})(?:-([0-9]{1,5}))?")
_AddressScope = tuple[bool, bool, str | None]


class _HostPortPool(NamedTuple):
    container: str
    ip: str
    start: int
    end: int
    protocol: str


def _range(value: str | None) -> tuple[int, int]:
    if value is None:
        return 1, 65535
    match = re.fullmatch(r"([0-9]{1,5})-([0-9]{1,5})", value)
    if match:
        low, high = map(int, match.groups())
        if 1 <= low <= high <= 65535:
            return low, high
    raise InvalidArgument('Use a port range such as "18000-18999" within 1-65535.')


def _host_span(value: object) -> tuple[int, int] | None:
    match = _PORT_SPAN.fullmatch(str(value or "").strip())
    if not match:
        return None
    low = int(match[1])
    high = int(match[2]) if match[2] is not None else low
    return (low, high) if 1 <= low <= high <= 65535 else None


def _normalize_container_port(private: object) -> str:
    text = str(private or "").strip()
    if "/" not in text:
        return f"{text}/tcp" if text else "tcp"
    port, _, proto = text.rpartition("/")
    return f"{port}/{(proto or 'tcp').lower()}"


def _port_rows(
    facade: ReadOnlyDockerFacade, raw: dict[str, Any]
) -> Iterator[tuple[str, tuple[int, int], str]]:
    published = False
    for port in raw.get("Ports") or []:
        private = port.get("PrivatePort")
        if not private:
            continue
        proto = (port.get("Type") or "tcp").lower()
        if span := _host_span(port.get("PublicPort")):
            published = True
            yield port.get("IP") or "", span, f"{private}/{proto}"
    if not published and raw.get("State") != "running":
        # The Engine list endpoint drops published bindings for stopped containers.
        host = facade.inspect_container_raw(str(raw["Id"])).get("HostConfig") or {}
        for private, endpoints in (host.get("PortBindings") or {}).items():
            normalized_private = _normalize_container_port(private)
            for endpoint in endpoints or []:
                if not isinstance(endpoint, dict):
                    continue
                if span := _host_span(endpoint.get("HostPort")):
                    yield endpoint.get("HostIp") or "", span, normalized_private


def _address_scope(host_ip: str) -> _AddressScope:
    raw = host_ip.strip()
    if not raw:
        return True, True, None
    candidate = raw[1:-1] if raw.startswith("[") and raw.endswith("]") else raw
    try:
        parsed = ip_address(candidate)
    except ValueError:
        return False, False, raw
    if parsed.version == 4:
        return (True, False, None) if parsed.is_unspecified else (False, False, f"4:{parsed}")
    return (False, True, None) if parsed.is_unspecified else (False, False, f"6:{parsed}")


def _scopes_overlap(left: _AddressScope, right: _AddressScope) -> bool:
    v4_l, v6_l, ip_l = left
    v4_r, v6_r, ip_r = right
    if (v4_l and v6_l) or (v4_r and v6_r):
        return True
    if ip_l is not None and ip_l == ip_r:
        return True
    touches_v4_l = v4_l or (ip_l is not None and ip_l.startswith("4:"))
    touches_v4_r = v4_r or (ip_r is not None and ip_r.startswith("4:"))
    if (v4_l and touches_v4_r) or (v4_r and touches_v4_l):
        return True
    touches_v6_l = v6_l or (ip_l is not None and ip_l.startswith("6:"))
    touches_v6_r = v6_r or (ip_r is not None and ip_r.startswith("6:"))
    return (v6_l and touches_v6_r) or (v6_r and touches_v6_l)


def _colliding(group: list[PortBindingEntry]) -> list[PortBindingEntry]:
    if len({b.container_name for b in group}) < 2:
        return []
    scopes = [_address_scope(b.host_ip) for b in group]
    distinct = {(b.container_name, scopes[i]) for i, b in enumerate(group)}
    return [
        b
        for i, b in enumerate(group)
        if any(
            other_name != b.container_name and _scopes_overlap(scopes[i], other_scope)
            for other_name, other_scope in distinct
        )
    ]


def _ports_key(binding: PortBindingEntry) -> tuple[int, str]:
    _, sep, proto = binding.container_port.rpartition("/")
    return binding.host_port, (proto if sep else "tcp").lower()


def _pool_hint(
    pools: list[_HostPortPool], fixed: list[PortBindingEntry], language: str
) -> str | None:
    """Docker allocates one port per pool. Check full pools even for narrow filters."""
    if not pools:
        return None
    active: defaultdict[tuple[int, str], set[_AddressScope]] = defaultdict(set)
    for binding in fixed:
        if binding.container_state in {"running", "paused"}:
            active[_ports_key(binding)].add(_address_scope(binding.host_ip))

    def covered(pool: _HostPortPool) -> bool:
        if pool.end - pool.start + 1 > len(active):
            return False
        scope = _address_scope(pool.ip)
        return all(
            any(_scopes_overlap(scope, other) for other in active.get((port, pool.protocol), ()))
            for port in range(pool.start, pool.end + 1)
        )

    blocked = [pool for pool in pools if covered(pool)]
    example = min(blocked or pools)
    return translate(
        language,
        "Docker chooses one port per range. Active bindings cover all choices in "
        "{blocked} of {total} ranges. {container} requests {start}-{end}/{protocol}.",
        blocked=len(blocked),
        total=len(pools),
        container=example.container,
        start=example.start,
        end=example.end,
        protocol=example.protocol,
    )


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


@_consistent_read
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
    pools: list[_HostPortPool] = []
    for raw in facade.list_containers_raw(all_containers=True):
        project = compose_label(raw.get("Labels") or {}, "project")
        if project_prefix is not None and not (project or "_standalone").startswith(project_prefix):
            continue
        try:
            declared_ports = list(_port_rows(facade, raw))
        except RuntimeFailure as exc:
            if exc.error.code == "CONTAINER_NOT_FOUND":
                continue
            raise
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
        for ip, (start, end), private in declared_ports:
            private = clean(private, settings)
            ip = clean(ip, settings)
            if start != end:
                if start <= high and end >= low:
                    protocol = private.rpartition("/")[2]
                    pools.append(_HostPortPool(name, ip, start, end, protocol))
                continue
            bindings.append(
                PortBindingEntry(
                    container_name=name,
                    compose_project=project,
                    container_state=state,
                    host_ip=ip,
                    host_port=start,
                    container_port=private,
                )
            )
    hint = _pool_hint(pools, bindings, settings.language)
    if port_range is not None:
        bindings = [b for b in bindings if low <= b.host_port <= high]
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
        hint=hint,
    )
