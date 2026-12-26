import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from docklens_mcp.analyzers.fault import inspect_container_fault
from docklens_mcp.analyzers.network import analyze_network_ports
from docklens_mcp.analyzers.overview import list_stacks_overview
from docklens_mcp.config import Settings
from docklens_mcp.pipeline.budgeter import estimate_tokens
from docklens_mcp.runtime.facade import RuntimeFailure
from docklens_mcp.schemas import UNTRUSTED_DATA_NOTICE, ErrorPayload, InvalidArgument

SETTINGS = Settings()
FULL = Settings(default_token_budget=4000)
FIXTURES = Path(__file__).parent / "fixtures"


class FakeReadOnlyFacade:
    runtime_endpoint = "unix:///var/run/docker.sock"

    def __init__(self) -> None:
        self.summaries: list[dict[str, Any]] = []
        self.inspects: dict[str, dict[str, Any]] = {}
        self.networks: list[dict[str, Any]] = []
        self.stats: dict[str, Any] = {}
        self.stats_calls: list[str] = []
        self.inspect_calls: list[str] = []
        self.list_calls = 0

    def fixture(self, name: str) -> dict[str, Any]:
        result: dict[str, Any] = json.loads(
            (FIXTURES / f"inspect_{name}_container.json").read_text("utf-8")
        )
        self.inspects[name] = result
        return result

    def add(self, name: str, state: str, project: str | None, network: str) -> dict[str, Any]:
        raw = {
            "Id": name,
            "Names": ["/" + name],
            "State": state,
            "Status": "Up 2 hours" if state == "running" else state,
            "Image": "local:latest",
            "Labels": {"com.docker.compose.project": project, "com.docker.compose.service": name},
            "NetworkSettings": {
                "Networks": {network: {"IPAddress": "172.22.0.3", "Aliases": [name]}}
            },
        }
        self.summaries.append(raw)
        self.inspects[name] = {"State": {"Status": state, "ExitCode": 0}, "RestartCount": 2}
        return raw

    def list_containers_raw(self, all_containers: bool = True) -> list[dict[str, Any]]:
        assert all_containers
        self.list_calls += 1
        return self.summaries

    def inspect_container_raw(self, container: str) -> dict[str, Any]:
        self.inspect_calls.append(container)
        return self.inspects[container]

    def list_networks_raw(self) -> list[dict[str, Any]]:
        return self.networks

    def snapshot_stats_raw(self, container: str) -> dict[str, Any]:
        self.stats_calls.append(container)
        return self.stats

    def fetch_logs_raw(
        self,
        container: str,
        *,
        since: datetime | int | None = None,
        until: datetime | int | None = None,
        tail: int | None = None,
        max_bytes: int = 4_194_304,
    ) -> tuple[bytes, bool]:
        raise AssertionError("Unexpected logs request")


def test_overview_counts_filters_truncation_and_hints() -> None:
    facade = FakeReadOnlyFacade()
    facade.add("migrated", "exited", "demo", "demo_default")
    facade.add("worker", "running", "demo", "demo_default")
    gateway = facade.add("gateway", "running", "demo", "demo_default")
    gateway["Status"] = "Up 2 hours (unhealthy)"
    gateway["Ports"] = [{"PrivatePort": 80, "PublicPort": 18080, "IP": "127.0.0.1", "Type": "tcp"}]
    facade.inspects["gateway"]["State"]["Health"] = {"Status": "unhealthy"}
    facade.add("other", "dead", None, "bridge")
    result = list_stacks_overview(facade, SETTINGS, "dem")
    assert result.data and result.data.total_containers == 3
    (stack,) = result.data.stacks
    assert (stack.project, stack.total_count, stack.abnormal_count) == ("demo", 3, 1)
    assert [c.name for c in stack.containers] == ["gateway", "migrated", "worker"]
    assert stack.containers[0].ports == ["127.0.0.1:18080->80/tcp"]
    assert stack.containers[1].exit_code == 0 and not stack.containers[1].is_abnormal
    assert [c.restart_count for c in stack.containers] == [2, 2, None]
    assert stack.containers[2].oom_killed is None
    assert result.meta.next_hint and "gateway" in result.meta.next_hint
    assert facade.inspect_calls == ["migrated", "gateway"] and facade.list_calls == 1
    for n in range(100):
        facade.add(f"normal-{n}", "running", "demo", "demo_default")
    truncated = list_stacks_overview(facade, SETTINGS)
    assert (
        truncated.data
        and truncated.meta.estimated_tokens == estimate_tokens(truncated.model_dump_json()) <= 600
    )
    briefs = [c for s in truncated.data.stacks for c in s.containers]
    assert {c.name for c in briefs if c.is_abnormal} == {"other", "gateway"}
    assert truncated.meta.truncation.omitted_items == 104 - len(briefs)
    abnormal = list_stacks_overview(facade, SETTINGS, only_abnormal=True)
    assert abnormal.data and [g.project for g in abnormal.data.stacks] == ["_standalone", "demo"]
    assert abnormal.data.total_containers == 104 and abnormal.data.abnormal_containers == 2
    assert all(c.is_abnormal for g in abnormal.data.stacks for c in g.containers)
    assert facade.list_calls == 3
    assert facade.inspect_calls == ["migrated", "gateway", *(["migrated", "gateway", "other"] * 2)]


@pytest.mark.parametrize("only_abnormal", [False, True])
def test_healthy_running_fleet_uses_one_list_rpc(only_abnormal: bool) -> None:
    facade = FakeReadOnlyFacade()
    statuses = {
        "none": "Up 2 hours",
        "healthy": "Up 1 day (healthy)",
        "starting": "Up 3 seconds (health: starting)",
    }
    for i in range(120):
        health = list(statuses)[i % len(statuses)]
        row = facade.add(f"{i:03d}-{health}", "running", "app", "bridge")
        row["Status"] = statuses[health]
    result = list_stacks_overview(facade, SETTINGS, only_abnormal=only_abnormal)
    assert facade.list_calls == 1 and not facade.inspect_calls
    assert (
        result.data and result.data.total_containers == 120 and result.data.abnormal_containers == 0
    )
    if only_abnormal:
        assert result.data.stacks == []
    else:
        (stack,) = result.data.stacks
        assert {brief.health for brief in stack.containers} == set(statuses)
        for brief in stack.containers:
            assert brief.health == brief.name.split("-")[1]
            assert (
                brief.exit_code is None and brief.oom_killed is None and brief.restart_count is None
            )


@pytest.mark.parametrize(
    "status",
    ["", "Unknown", "Up 1 minute (unknown)", "Up 1 minute (unhealthy)", "Up 2 minutes - unhealthy"],
)
def test_ambiguous_or_unhealthy_summary_is_inspected(status: str) -> None:
    facade = FakeReadOnlyFacade()
    row = facade.add("db", "running", None, "bridge")
    row["Status"] = status
    facade.inspects["db"]["State"]["Health"] = {"Status": "unhealthy"}
    result = list_stacks_overview(facade, SETTINGS, only_abnormal=True)
    assert facade.inspect_calls == ["db"]
    assert result.data and result.data.abnormal_containers == 1
    assert result.data.stacks[0].containers[0].health == "unhealthy"


def test_fault_offline_oom_skips_live_stats_and_redacts() -> None:
    facade = FakeReadOnlyFacade()
    facade.fixture("oom")
    result = inspect_container_fault(facade, SETTINGS, "oom", include_stats=True)
    assert result.meta.untrusted_data_notice == UNTRUSTED_DATA_NOTICE
    assert result.data and result.data.is_abnormal
    data = result.data
    assert (data.name, data.id, data.compose_project) == (
        "batch-worker",
        "6eb876cfa30d",
        "nightshift",
    )
    assert (
        data.exit_code == 137 and data.exit_reason == "Killed by Linux OOM killer (SIGKILL / 137)"
    )
    assert data.oom_killed and data.health == "none" and data.recent_health_logs == []
    assert (
        data.resource_limits.memory_limit_mb == 256 and data.resource_limits.cpu_limit_cores == 1.5
    )
    assert data.resource_limits.pids_limit == 64 and data.mounts[0].read_only
    assert data.finished_at == "2026-12-08T10:06:40.000Z" and data.restart_policy == "on-failure"
    assert (
        data.stats is None
        and data.stats_note == "Container is not running; skipped live stats snapshot."
    )
    assert facade.stats_calls == []
    assert "fixture-db-demo-only" not in result.model_dump_json()
    assert [(e.value, e.redacted) for e in data.env if e.key == "DB_PASSWORD"] == [
        ("[REDACTED]", True)
    ]
    without = inspect_container_fault(facade, SETTINGS, "oom", include_env=False)
    assert without.data and without.data.env == []


def test_fault_health_stats_and_resource_limits() -> None:
    facade = FakeReadOnlyFacade()
    raw = facade.fixture("unhealthy")
    raw["HostConfig"].update({"NanoCpus": 0, "CpuQuota": 50000, "CpuPeriod": 100000})
    facade.stats = {
        "cpu_stats": {
            "cpu_usage": {"total_usage": 150},
            "system_cpu_usage": 1100,
            "online_cpus": 2,
        },
        "precpu_stats": {"cpu_usage": {"total_usage": 100}, "system_cpu_usage": 1000},
        "memory_stats": {"usage": 2**26, "limit": 2**27},
        "pids_stats": {"current": 4},
    }
    result = inspect_container_fault(facade, SETTINGS, "unhealthy", include_stats=True)
    assert result.data and result.data.stats and result.data.is_abnormal
    data = result.data
    assert (
        data.finished_at is None
        and data.exit_code is None
        and data.resource_limits.cpu_limit_cores == 0.5
    )
    assert [x.started_at for x in data.recent_health_logs] == [
        "2026-12-08T10:01:00.000Z",
        "2026-12-08T10:01:30.000Z",
        "2026-12-08T10:02:00.000Z",
    ]
    assert "fixture-probe" not in result.model_dump_json() and all(
        "HTTP 503" in h.output for h in data.recent_health_logs
    )
    assert result.meta.truncation.omitted_items == 1
    assert data.stats and data.stats.cpu_percent == 100.0 and data.stats.pids_current == 4
    assert (data.stats.memory_usage_mb, data.stats.memory_limit_mb, data.stats.memory_percent) == (
        64,
        128,
        50,
    )
    assert facade.stats_calls == [raw["Id"]]
    facade.stats = {}
    result = inspect_container_fault(facade, SETTINGS, "unhealthy", include_stats=True)
    assert result.data and result.data.stats and result.data.stats.cpu_percent == 0.0


@pytest.mark.parametrize(
    ("code", "meaning"),
    [
        (0, "Clean exit"),
        (1, "general error"),
        (125, "daemon/run"),
        (126, "permission"),
        (127, "not found"),
        (130, "SIGINT"),
        (137, "external SIGKILL"),
        (139, "Segmentation fault"),
        (143, "SIGTERM"),
        (42, "Non-zero"),
    ],
)
def test_exit_code_map(code: int, meaning: str) -> None:
    facade = FakeReadOnlyFacade()
    raw = facade.fixture("oom")
    raw["State"].update(ExitCode=code, OOMKilled=False)
    result = inspect_container_fault(facade, SETTINGS, "oom")
    assert result.data and result.data.exit_reason and meaning in result.data.exit_reason
    assert result.data.is_abnormal == (code != 0)


def test_env_cap_preserves_developer_signals_and_requested_budget() -> None:
    facade = FakeReadOnlyFacade()
    raw = facade.fixture("oom")
    raw["Config"]["Env"] = [f"OPTION_{i}=z" for i in range(80)] + [
        "DB_URL=local",
        "SIGNING_SALT=sampleprivate",
    ]
    settings = Settings(default_token_budget=4000, extra_redact_keys=("SIGNING_SALT",))
    result = inspect_container_fault(facade, settings, "oom")
    assert result.data and len(result.data.env) == 40
    assert result.meta.truncation.omitted_items == 42
    assert [v.key for v in result.data.env[:2]] == ["DB_URL", "SIGNING_SALT"]
    assert "sampleprivate" not in result.model_dump_json()
    raw["Name"] = "/" + "名" * 900
    raw["Config"]["Image"] = "图" * 1000
    result = inspect_container_fault(facade, Settings(default_token_budget=300), "oom")
    assert result.data and result.data.exit_code == 137
    assert result.meta.truncation.is_truncated and estimate_tokens(result.model_dump_json()) <= 300
    with pytest.raises(InvalidArgument):
        inspect_container_fault(facade, SETTINGS, " ")


def test_network_stopped_bindings_conflict_isolation_and_filtering() -> None:
    facade = FakeReadOnlyFacade()
    api = facade.add("api", "running", "demo", "demo_default")
    api["Ports"] = [
        {"PublicPort": 18080, "PrivatePort": 80, "IP": "127.0.0.1", "Type": "tcp"},
        {"PublicPort": 18080, "PrivatePort": 80, "IP": "127.0.0.1", "Type": "udp"},
    ]
    facade.add("stopped", "exited", "demo", "bridge")
    facade.inspects["stopped"]["HostConfig"] = {
        "PortBindings": {"8080/tcp": [{"HostIp": "0.0.0.0", "HostPort": "18080"}]}
    }
    facade.add("worker", "running", "demo", "bridge")
    other = facade.add("other", "running", "outside", "outside_default")
    other["Ports"] = [{"PublicPort": 18081, "PrivatePort": 8080, "Type": "tcp"}]
    facade.networks = [
        {
            "Name": "demo_default",
            "Driver": "bridge",
            "IPAM": {"Config": [{"Subnet": "172.22.0.0/16"}]},
        },
        {"Name": "unused", "Driver": "bridge"},
    ]
    result = analyze_network_ports(facade, FULL, "dem", "18080-18080")
    assert result.data and result.data.host_process_visibility == "docker_only"
    assert (
        not result.meta.truncation.is_truncated and result.data.port_range_filter == "18080-18080"
    )
    assert len(result.data.port_bindings) == 3
    (collision,) = result.data.collisions
    assert (collision.host_port, collision.protocol) == (18080, "tcp")
    assert [b.container_state for b in collision.bindings] == ["running", "exited"]
    assert facade.inspect_calls == ["stopped"]
    (warning,) = result.data.isolation_warnings
    assert warning.container_name == "worker"
    bridge, user = result.data.networks
    assert bridge.network_name == "bridge" and [m.container_name for m in bridge.members] == [
        "stopped",
        "worker",
    ]
    assert user.subnet == "172.22.0.0/16" and user.members[0].aliases == ["api"]
    all_networks = analyze_network_ports(facade, FULL)
    assert all_networks.data and "unused" in [n.network_name for n in all_networks.data.networks]
    assert len(all_networks.data.port_bindings) == 4


def test_different_host_ips_and_duplicate_bindings_on_same_container() -> None:
    facade = FakeReadOnlyFacade()
    for i, ip in enumerate(["127.0.0.1", "127.0.0.2"]):
        raw = facade.add(f"svc-{i}", "running", None, "bridge")
        raw["Ports"] = [
            {"IP": ip, "PublicPort": 12000, "PrivatePort": private} for private in [80, 81]
        ]
    result = analyze_network_ports(facade, FULL)
    assert result.data and result.data.collisions == [] and result.data.isolation_warnings == []


@pytest.mark.parametrize("value", ["-1-99", "20-10", " 1-3", "0-80", "1-65536", "1.0-8", "１-３"])
def test_bad_port_range_rejected_before_rpc(value: str) -> None:
    with pytest.raises(InvalidArgument, match="18000-18999"):
        analyze_network_ports(FakeReadOnlyFacade(), SETTINGS, port_range=value)


def test_overview_keeps_abnormal_identities_despite_oversized_port_list() -> None:
    facade = FakeReadOnlyFacade()
    first = facade.add("a-gateway", "exited", "demo", "demo_default")
    facade.inspects["a-gateway"]["State"].update(ExitCode=137, OOMKilled=True)
    first["Ports"] = [
        {"PublicPort": p, "PrivatePort": 80, "IP": "0.0.0.0", "Type": "tcp"}
        for p in range(20000, 20500)
    ]
    second = facade.add("b-worker", "running", "demo", "demo_default")
    second["Status"] = "Up 2 hours (unhealthy)"
    facade.inspects["b-worker"]["State"]["Health"] = {"Status": "unhealthy"}
    second["Labels"]["com.docker.compose.service"] = "worker" * 200
    for index in range(30):
        facade.add(f"healthy-{index}", "running", "demo", "demo_default")

    result = list_stacks_overview(facade, SETTINGS)
    assert (
        result.data and result.data.abnormal_containers == 2 and result.data.total_containers == 32
    )
    (stack,) = result.data.stacks
    a, b = stack.containers[:2]
    assert (a.id, a.name, a.exit_code, a.oom_killed) == ("a-gateway", "a-gateway", 137, True)
    assert (b.id, b.name, b.health, b.is_abnormal) == ("b-worker", "b-worker", "unhealthy", True)
    assert a.ports == [] and result.meta.truncation.is_truncated
    assert result.meta.truncation.omitted_items == 32 - len(stack.containers)
    assert (
        result.meta.truncation.suggestion and "Inspect by ID" in result.meta.truncation.suggestion
    )
    assert result.meta.estimated_tokens == estimate_tokens(result.model_dump_json()) <= 600


def test_compact_fault_honors_minimum_budget_with_large_compose_labels() -> None:
    facade = FakeReadOnlyFacade()
    raw = facade.fixture("oom")
    raw["Config"]["Labels"].update(
        {
            "com.docker.compose.project": "large_project_" * 150,
            "com.docker.compose.service": "large_service_" * 150,
        }
    )
    result = inspect_container_fault(
        facade, Settings(default_token_budget=300), "oom", include_stats=True
    )
    assert result.data and result.data.id == raw["Id"][:12] and result.data.oom_killed
    assert result.meta.truncation.is_truncated and result.meta.truncation.omitted_items > 0
    assert result.meta.estimated_tokens == estimate_tokens(result.model_dump_json()) <= 300


def test_overview_orders_stacks_by_name_but_retains_abnormal_rows_first() -> None:
    facade = FakeReadOnlyFacade()
    facade.add("calm", "running", "aaa", "aaa_default")
    facade.add("broken", "exited", "zzz", "zzz_default")
    facade.inspects["broken"]["State"]["ExitCode"] = 1
    result = list_stacks_overview(facade, SETTINGS)
    assert result.data and [s.project for s in result.data.stacks] == ["aaa", "zzz"]
    assert [c.is_abnormal for s in result.data.stacks for c in s.containers] == [False, True]
    for n in range(120):
        facade.add(f"calm-{n:03d}", "running", "aaa", "aaa_default")
    trimmed = list_stacks_overview(facade, SETTINGS)
    assert trimmed.data and trimmed.meta.truncation.omitted_items > 0
    assert trimmed.meta.estimated_tokens <= 600
    shown = {c.name: c for s in trimmed.data.stacks for c in s.containers}
    assert shown["broken"].is_abnormal
    assert (trimmed.data.total_containers, trimmed.data.abnormal_containers) == (122, 1)
    totals = {s.project: (s.total_count, s.abnormal_count) for s in trimmed.data.stacks}
    assert totals["zzz"] == (1, 1) and totals.get("aaa", (121, 0)) == (121, 0)


def test_fault_probe_history_and_stats_yield_to_the_budget() -> None:
    facade = FakeReadOnlyFacade()
    raw = facade.fixture("unhealthy")
    assert len(raw["State"]["Health"]["Log"]) > 3
    facade.stats = {"memory_stats": {"usage": 2**20}, "pids_stats": {"current": 7}}
    full = inspect_container_fault(facade, SETTINGS, "unhealthy", include_stats=True)
    assert full.data and len(full.data.recent_health_logs) == 3
    assert full.data.stats and full.data.stats.pids_current == 7
    tight = inspect_container_fault(
        facade, Settings(default_token_budget=300), "unhealthy", include_stats=True
    )
    assert tight.data and tight.data.health == "unhealthy" and tight.data.recent_health_logs == []
    assert tight.meta.estimated_tokens <= 300
    raw["Name"] = "/" + "n" * 900
    raw["Config"]["Labels"]["com.docker.compose.service"] = "s" * 900
    minimal = inspect_container_fault(
        facade, Settings(default_token_budget=300), "unhealthy", include_stats=True
    )
    assert facade.stats_calls == [raw["Id"]] * 3
    assert minimal.data and minimal.data.stats is None and minimal.data.health == "unhealthy"
    assert minimal.meta.estimated_tokens <= 300


def test_fault_env_masks_recognized_secrets_but_keeps_ordinary_values() -> None:
    facade = FakeReadOnlyFacade()
    facade.fixture("oom")
    result = inspect_container_fault(facade, FULL, "oom")
    assert result.data
    env = {e.key: (e.value, e.redacted) for e in result.data.env}
    assert env["APP_MODE"] == ("production", False)
    assert env["DB_PASSWORD"] == ("[REDACTED]", True)


def test_network_prefix_filters_before_collision_detection() -> None:
    facade = FakeReadOnlyFacade()
    for name in ("shop", "blog"):
        row = facade.add(f"{name}-web", "running", name, f"{name}_default")
        row["Ports"] = [{"PublicPort": 8080, "PrivatePort": 80, "IP": "0.0.0.0", "Type": "tcp"}]
    everything = analyze_network_ports(facade, FULL, port_range="8080-8080")
    assert everything.data and [c.host_port for c in everything.data.collisions] == [8080]
    scoped = analyze_network_ports(facade, FULL, "shop", "8080-8080")
    assert scoped.data and scoped.data.collisions == []
    assert [b.container_name for b in scoped.data.port_bindings] == ["shop-web"]


def test_vanished_container_during_overview_or_network_scan_is_skipped() -> None:
    facade = FakeReadOnlyFacade()
    facade.add("alive", "running", "demo", "demo_default")
    vanished = facade.add("ephemeral", "exited", "demo", "demo_default")
    del facade.inspects["ephemeral"]

    def inspect_or_404(container: str) -> dict[str, Any]:
        facade.inspect_calls.append(container)
        if container == vanished["Id"]:
            raise RuntimeFailure(
                ErrorPayload(
                    code="CONTAINER_NOT_FOUND",
                    message="Container name or ID not found.",
                    remediation="Use list_stacks_overview to choose an existing name or ID.",
                )
            )
        return facade.inspects[container]

    facade.inspect_container_raw = inspect_or_404  # type: ignore[method-assign]
    ov = list_stacks_overview(facade, SETTINGS)
    assert ov.ok and ov.data and ov.data.total_containers == 1
    assert [c.name for s in ov.data.stacks for c in s.containers] == ["alive"]

    net = analyze_network_ports(facade, FULL)
    assert net.ok and net.data
    assert [m.container_name for n in net.data.networks for m in n.members] == ["alive"]


def test_network_default_tcp_protocol_ip_family_scopes_and_malformed_ports() -> None:
    facade = FakeReadOnlyFacade()
    v4_wild = facade.add("v4-wild", "running", "demo", "demo_default")
    v4_wild["Ports"] = [{"PublicPort": 8080, "PrivatePort": 80, "IP": "0.0.0.0", "Type": "tcp"}]
    v6_loop = facade.add("v6-loop", "running", "demo", "demo_default")
    v6_loop["Ports"] = [{"PublicPort": 8080, "PrivatePort": 80, "IP": "::1", "Type": "tcp"}]
    # IPv4 wildcard 0.0.0.0 does not collide with IPv6 loopback ::1.
    no_clash = analyze_network_ports(facade, FULL, port_range="8080-8080")
    assert no_clash.data and no_clash.data.collisions == []

    # Stopped container declaring PortBindings without '/tcp', bracketed IPv6, port range, and junk.
    facade.add("stopped", "exited", "demo", "demo_default")
    facade.inspects["stopped"]["HostConfig"] = {
        "PortBindings": {
            "80": [{"HostIp": "127.0.0.1", "HostPort": "8080"}],
            "9000/tcp": [
                {"HostIp": "[::1]", "HostPort": "9000-9001"},
                {"HostIp": "0.0.0.0", "HostPort": "0"},
                {"HostIp": "0.0.0.0", "HostPort": "invalid"},
            ],
        }
    }
    v6_peer = facade.add("v6-peer", "running", "demo", "demo_default")
    v6_peer["Ports"] = [{"PublicPort": 9001, "PrivatePort": 90, "IP": "0::1", "Type": "tcp"}]

    # The original range can still select 9000. Only a fixed 9001 must collide.
    dynamic = analyze_network_ports(facade, FULL)
    assert dynamic.data and [c.host_port for c in dynamic.data.collisions] == [8080]
    assert dynamic.meta.next_hint and "0 of 1" in dynamic.meta.next_hint
    assert "9000-9001/tcp" in dynamic.meta.next_hint
    assert [b.host_port for b in dynamic.data.port_bindings] == [8080, 8080, 8080, 9001]
    facade.inspects["stopped"]["HostConfig"]["PortBindings"]["90/tcp"] = [
        {"HostIp": "[::1]", "HostPort": "9001"}
    ]
    audit = analyze_network_ports(facade, FULL)
    assert audit.data
    collisions = {
        (c.host_port, c.protocol): [b.container_name for b in c.bindings]
        for c in audit.data.collisions
    }
    assert collisions == {
        (8080, "tcp"): ["stopped", "v4-wild"],
        (9001, "tcp"): ["stopped", "v6-peer"],
    }


@pytest.mark.parametrize(
    "state,ip,protocol,covered",
    [
        ("running", "0.0.0.0", "tcp", 1),
        ("paused", "127.0.0.1", "tcp", 1),
        ("exited", "127.0.0.1", "tcp", 0),
        ("running", "::", "tcp", 0),
        ("running", "127.0.0.2", "tcp", 0),
        ("running", "127.0.0.1", "udp", 0),
    ],
)
def test_dynamic_pool_checks_every_choice_even_under_a_narrow_filter(
    state: str, ip: str, protocol: str, covered: int
) -> None:
    facade = FakeReadOnlyFacade()
    facade.add("stopped", "exited", "demo", "bridge")
    facade.inspects["stopped"]["HostConfig"] = {
        "PortBindings": {"80": [{"HostIp": "127.0.0.1", "HostPort": "9000-9001"}]}
    }
    a = facade.add("a", "running", "demo", "bridge")
    a["Ports"] = [{"PublicPort": 9001, "PrivatePort": 80, "IP": "0.0.0.0"}]
    b = facade.add("b", state, "other", "bridge")
    b["Ports"] = [{"PublicPort": 9000, "PrivatePort": 80, "IP": ip, "Type": protocol}]
    audit = analyze_network_ports(facade, FULL, port_range="9001-9001")
    assert audit.data and audit.data.collisions == []
    assert [b.container_name for b in audit.data.port_bindings] == ["a"]
    assert audit.meta.next_hint and f"{covered} of 1" in audit.meta.next_hint
    scoped = analyze_network_ports(facade, FULL, project_prefix="demo")
    assert scoped.meta.next_hint and "0 of 1" in scoped.meta.next_hint
    outside = analyze_network_ports(facade, FULL, port_range="9010-9020")
    assert outside.meta.next_hint is None


def test_full_dynamic_range_is_one_pool_and_identical_bounds_are_fixed() -> None:
    facade = FakeReadOnlyFacade()
    facade.add("stopped", "exited", None, "bridge")
    facade.inspects["stopped"]["HostConfig"] = {
        "PortBindings": {
            "80/tcp": [{"HostPort": "1-65535"}],
            "8080/tcp": [{"HostPort": "9001-9001"}],
            "81/udp": [{"HostPort": "2048-0"}, {"HostPort": "1-65536"}],
        }
    }
    audit = analyze_network_ports(facade, Settings(language="zh"))
    assert audit.data and audit.data.collisions == []
    assert [row.host_port for row in audit.data.port_bindings] == [9001]
    assert audit.meta.next_hint and "共 1 个范围" in audit.meta.next_hint
    assert "1-65535/tcp" in audit.meta.next_hint
    assert audit.meta.estimated_tokens <= 1200
