import json
import os
import socket
import struct
import sys
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
from requests import Response
from requests.exceptions import SSLError, Timeout

from docklens_mcp.analyzers.logs import diagnose_logs, fetch_log_slice
from docklens_mcp.config import Settings
from docklens_mcp.runtime import discovery
from docklens_mcp.runtime.facade import RuntimeFailure, _bounded_tail
from docklens_mcp.runtime.manager import RuntimeManager

ENGINE_ID = "0123456789abcdef" * 4


@pytest.fixture
def clean_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for var in (
        "DOCKER_HOST",
        "DOCKLENS_DOCKER_HOST",
        "DOCKER_CONTEXT",
        "DOCKER_CONFIG",
        "DOCKER_TLS",
        "DOCKER_TLS_VERIFY",
        "DOCKER_CERT_PATH",
        "XDG_RUNTIME_DIR",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("TMPDIR", str(tmp_path / "temp"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    return tmp_path


def test_discovery_priority_and_context(clean_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = clean_home / ".docker"
    for slug, text in [
        ("000", "{"),
        ("100", json.dumps({"Name": "other"})),
        ("200", json.dumps({"Name": "work", "Endpoints": {"docker": {"Host": "ssh://dev@work"}}})),
    ]:
        meta = root / "contexts/meta" / slug
        meta.mkdir(parents=True)
        (meta / "meta.json").write_text(text, encoding="utf-8")
    (root / "config.json").write_text('{"currentContext":"work"}', encoding="utf-8")
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv("DOCKLENS_DOCKER_HOST", "ssh://dev@first")
    monkeypatch.setenv("DOCKER_HOST", "tcp://second:2375")
    monkeypatch.setattr(discovery, "_is_socket", lambda path: True)
    assert discovery.candidate_docker_urls() == [
        "ssh://dev@first",
        "tcp://second:2375",
        "ssh://dev@work",
        f"unix:///{clean_home.as_posix().lstrip('/')}/.orbstack/run/docker.sock",
        f"unix:///{clean_home.as_posix().lstrip('/')}/.docker/run/docker.sock",
        f"unix:///{clean_home.as_posix().lstrip('/')}/.colima/default/docker.sock",
        f"unix:///{clean_home.as_posix().lstrip('/')}/.rd/docker.sock",
        f"unix:///{clean_home.as_posix().lstrip('/')}/.local/share/containers/podman/machine/podman.sock",
        "unix:///var/run/docker.sock",
    ]
    (root / "config.json").write_bytes(b"\xff")
    assert "ssh://dev@work" not in discovery.candidate_docker_urls()
    (root / "config.json").write_text('{"currentContext":"default"}', encoding="utf-8")
    monkeypatch.setenv("DOCKER_HOST", "ssh://dev@first")
    assert discovery.candidate_docker_urls().count("ssh://dev@first") == 1


def test_linux_rootless(clean_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "getuid", lambda: 1122, raising=False)
    monkeypatch.setattr(discovery, "_is_socket", lambda path: True)
    assert discovery.candidate_docker_urls() == [
        "unix:///run/user/1122/docker.sock",
        "unix:///run/user/1122/podman/podman.sock",
        f"unix:///{clean_home.as_posix().lstrip('/')}/.docker/desktop/docker.sock",
        f"unix:///{clean_home.as_posix().lstrip('/')}/.rd/docker.sock",
        "unix:///var/run/docker.sock",
        "unix:///run/podman/podman.sock",
    ]
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/custom")
    assert discovery.candidate_docker_urls()[0:2] == [
        "unix:///custom/docker.sock",
        "unix:///custom/podman/podman.sock",
    ]


def test_windows_without_uid(clean_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delattr(os, "getuid", raising=False)
    monkeypatch.setenv("DOCKER_HOST", "https://unsupported.invalid")
    with patch.object(discovery, "_is_socket", side_effect=AssertionError):
        assert discovery.candidate_docker_urls() == [
            "npipe:////./pipe/docker_engine",
            "npipe:////./pipe/dockerDesktopLinuxEngine",
        ]


def test_macos_named_profiles_and_podman_machines(
    clean_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    for relative in (
        ".colima/team-b/docker.sock",
        ".colima/team-a/docker.sock",
        ".colima/default/docker.sock",
        ".local/share/containers/podman/machine/development/podman.sock",
        "temp/podman/machine-z-api.sock",
        "temp/podman/machine-a-api.sock",
        "temp/podman/unrelated.sock",
    ):
        path = clean_home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    monkeypatch.setattr(discovery, "_is_socket", lambda path: True)
    base = f"unix:///{clean_home.as_posix().lstrip('/')}"
    explicit = base + "/.colima/team-b/docker.sock"
    result = discovery.candidate_docker_urls(Settings(docker_host=explicit))
    assert result == [
        explicit,
        base + "/.orbstack/run/docker.sock",
        base + "/.docker/run/docker.sock",
        base + "/.colima/default/docker.sock",
        base + "/.colima/team-a/docker.sock",
        base + "/.rd/docker.sock",
        base + "/.local/share/containers/podman/machine/podman.sock",
        base + "/.local/share/containers/podman/machine/development/podman.sock",
        base + "/temp/podman/machine-a-api.sock",
        base + "/temp/podman/machine-z-api.sock",
        "unix:///var/run/docker.sock",
    ]


@pytest.mark.skipif(os.name == "nt", reason="Unix socket file type")
def test_unix_paths_must_be_sockets(clean_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sockpath = Path("/tmp") / f"docklens-{os.getpid()}.sock"
    # macOS limits the total AF_UNIX pathname to 103 characters.
    regular = clean_home / "regular"
    regular.touch()
    monkeypatch.setenv("DOCKER_HOST", f"unix://{regular}")
    unix_family = getattr(socket, "AF_UNIX", None)
    assert unix_family is not None
    with socket.socket(unix_family) as sock:
        sock.bind(str(sockpath))
        try:
            result = discovery.candidate_docker_urls(Settings(docker_host=f"unix://{sockpath}"))
            assert result[0] == f"unix://{sockpath}" and f"unix://{regular}" not in result
        finally:
            sockpath.unlink()


def test_connection_fallback_closes_failed_probes_and_masks_credentials() -> None:
    first, second = Mock(), Mock()
    first.ping.return_value = False
    with (
        patch.object(
            discovery,
            "candidate_docker_urls",
            return_value=["ssh://private@one", "ssh://private@two"],
        ),
        patch(
            "docklens_mcp.runtime.discovery.docker.DockerClient", side_effect=[first, second]
        ) as new,
    ):
        client, endpoint = discovery.connect_docker(Settings())
    assert client is second and endpoint == "ssh://two"
    assert new.call_count == 2
    first.close.assert_called_once_with()
    second.close.assert_not_called()


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        (PermissionError(), "PERMISSION_DENIED"),
        (Timeout(), "DAEMON_TIMEOUT"),
        (ConnectionError("private text"), "RUNTIME_UNREACHABLE"),
    ],
)
def test_connection_failures_report_safe_details(fault: Exception, code: str) -> None:
    client = Mock()
    client.ping.side_effect = fault
    with (
        patch.object(discovery, "candidate_docker_urls", return_value=["ssh://private@one"]),
        patch("docklens_mcp.runtime.discovery.docker.DockerClient", return_value=client),
        pytest.raises(RuntimeFailure) as failure,
    ):
        discovery.connect_docker(Settings())
    assert failure.value.error.code == code
    assert "private" not in failure.value.error.model_dump_json()
    if code == "RUNTIME_UNREACHABLE":
        assert failure.value.error.details == {"tried_endpoints": ["ssh://one"]}
    if code == "PERMISSION_DENIED":
        assert failure.value.error.details == {"endpoint": "ssh://one"}
    client.close.assert_called_once_with()


def test_lazy_query_retry_and_close() -> None:
    first = Mock()
    first.api.networks.side_effect = ConnectionError()
    second = Mock()
    second.api.networks.return_value = [{"Name": "bridge"}]
    runtime = RuntimeManager(Settings())
    with patch(
        "docklens_mcp.runtime.manager.connect_docker",
        side_effect=[(first, "ssh://one"), (second, "ssh://two")],
    ) as connect:
        connect.assert_not_called()
        assert runtime.facade.list_networks_raw() == [{"Name": "bridge"}]
        assert runtime.facade.runtime_endpoint == "ssh://two"
        assert connect.call_count == 2
        first.close.assert_called_once_with()
        runtime.close()
        runtime.close()
        second.close.assert_called_once_with()
        with pytest.raises(RuntimeFailure):
            runtime.facade.list_networks_raw()
        assert connect.call_count == 2


def test_stop_after_one_reconnection() -> None:
    runtime = RuntimeManager(Settings())
    failed = Mock()
    failed.api.networks.side_effect = ConnectionResetError()
    with (
        patch(
            "docklens_mcp.runtime.manager.connect_docker", return_value=(failed, "ssh://two")
        ) as connect,
        pytest.raises(RuntimeFailure) as failure,
    ):
        runtime.facade.list_networks_raw()
    assert failure.value.error.code == "RUNTIME_UNREACHABLE"
    assert connect.call_count == 2 and failed.close.call_count == 2


def test_concurrent_close_waits_for_inflight_http() -> None:
    started, release = threading.Event(), threading.Event()

    def listing(*, all: bool) -> list[dict[str, str]]:
        started.set()
        assert release.wait(3)
        return [{"Id": "running"}]

    client = Mock()
    client.api.containers.side_effect = listing
    runtime = RuntimeManager(Settings())
    with (
        patch("docklens_mcp.runtime.manager.connect_docker", return_value=(client, "ssh://one")),
        ThreadPoolExecutor(max_workers=2) as threads,
    ):
        result = threads.submit(runtime.facade.list_containers_raw)
        assert started.wait(3)
        closing = threads.submit(runtime.close)
        client.close.assert_not_called()
        release.set()
        assert result.result(3) == [{"Id": "running"}]
        closing.result(3)
        client.close.assert_called_once_with()


def test_facade_sdk_calls_and_max_bytes() -> None:
    client = MagicMock()
    api = client.api
    api.logs.return_value = b"first\nsecond\nlast\n"
    api.hooks = {"response": []}
    runtime = RuntimeManager(Settings())
    with patch("docklens_mcp.runtime.manager.connect_docker", return_value=(client, "ssh://one")):
        readonly = runtime.facade
        assert {n for n in dir(readonly) if not n.startswith("_")} == {
            "runtime_endpoint",
            "list_containers_raw",
            "inspect_container_raw",
            "fetch_logs_raw",
            "snapshot_stats_raw",
            "list_networks_raw",
        }
        readonly.list_containers_raw(False)
        readonly.inspect_container_raw("/abc")
        readonly.snapshot_stats_raw("abc")
        api.containers.assert_called_once_with(all=False)
        api.inspect_container.assert_called_once_with("abc")
        api.stats.assert_called_once_with("abc", stream=False, one_shot=True)
        assert readonly.fetch_logs_raw("abc", since=1, until=2, tail=3, max_bytes=9) == (
            b"last\n",
            True,
        )
        api.logs.assert_called_once_with(
            "abc",
            stdout=True,
            stderr=True,
            stream=False,
            timestamps=True,
            follow=False,
            since=1,
            until=2,
            tail=3,
        )
        assert api.hooks == {"response": []}
        assert readonly.fetch_logs_raw("abc", max_bytes=12) == (b"second\nlast\n", True)
        assert readonly.fetch_logs_raw("abc", max_bytes=40) == (api.logs.return_value, False)
        api.logs.return_value = b"unterminated"
        assert readonly.fetch_logs_raw("abc", max_bytes=4) == (b"", True)
        with pytest.raises(ValueError):
            readonly.fetch_logs_raw("abc", max_bytes=0)


@pytest.fixture
def engine(
    clean_home: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Settings, list[str]]]:
    requests: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            requests.append(self.path)
            path = urlsplit(self.path).path
            status = 200
            if path == "/version":
                body = b'{"ApiVersion":"1.40"}'
            elif path.endswith("/_ping"):
                body = b"OK"
            elif path.endswith("/containers/json"):
                body = json.dumps(
                    [{"Names": ["/web-api", "/api-gateway"], "Id": ENGINE_ID}]
                ).encode()
            elif path.endswith(
                (
                    "/containers/lost/json",
                    "/containers/web-ap/json",
                    "/containers/0123456789ac/json",
                    f"/containers/{ENGINE_ID[:-1]}0/json",
                )
            ):
                status, body = 404, b'{"message":"absent"}'
            elif path.endswith("/containers/denied/json"):
                status, body = 403, b'{"message":"private detail"}'
            elif path.endswith("/stats"):
                query = parse_qs(urlsplit(self.path).query)
                assert query["stream"] == ["False"] and "one-shot" not in query
                body = b'{"pids_stats":{"current":9}}'
            elif path.endswith("/json"):
                body = json.dumps({"Config": {"Tty": "/tty/" in path}}).encode()
            elif path.endswith("/logs"):
                rows: tuple[bytes, ...] = (b"1234567890\n", b"abc\n", b"q\n")
                if "/precision/" in path:
                    rows = (
                        b"2026-12-08T00:00:00.900000000Z ERROR earlier\n",
                        b"2026-12-08T00:00:00.900000001Z ERROR boundary\n",
                    )
                if "/tty/" in path:
                    body = b"".join(rows)
                else:
                    body = b"".join(
                        struct.pack(">BxxxI", i % 2 + 1, len(row)) + row
                        for i, row in enumerate(rows)
                    )
            else:
                status, body = 404, b'{"message":"missing"}'
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    endpoint = f"tcp://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(discovery, "candidate_docker_urls", lambda config: [endpoint])
    try:
        yield Settings(docker_host=endpoint), requests
    finally:
        server.shutdown()
        serving.join(timeout=3)
        server.server_close()


def test_real_sdk_log_transport_bounds_tty_and_multiplexed_body(
    engine: tuple[Settings, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, requests = engine
    runtime = RuntimeManager(settings)
    original = Response.content

    def reject_buffered_logs(response: Response) -> bytes:
        assert not response.url.endswith("/logs") and "/logs?" not in response.url
        return bytes(original.__get__(response, Response))

    monkeypatch.setattr(Response, "content", property(reject_buffered_logs))
    for name in ("tty", "mux"):
        assert runtime.facade.fetch_logs_raw(name, max_bytes=6) == (b"abc\nq\n", True)
        assert runtime.facade.fetch_logs_raw(name, max_bytes=5) == (b"q\n", True)
        assert runtime.facade.fetch_logs_raw(name, max_bytes=17) == (b"1234567890\nabc\nq\n", False)
        rpc_paths = [
            urlsplit(p).path.rsplit("/", 1)[1] for p in requests if f"/containers/{name}/" in p
        ]
        assert rpc_paths == ["json", "logs"] * 3
    assert runtime.facade.snapshot_stats_raw("tty") == {"pids_stats": {"current": 9}}
    assert requests.count("/version") == 1
    runtime.close()


def test_sdk_sends_whole_seconds_but_slices_apply_the_exact_lower_bound(
    engine: tuple[Settings, list[str]],
) -> None:
    settings, requests = engine
    runtime = RuntimeManager(settings)
    lower = "2026-12-08T00:00:00.900000001Z"
    try:
        diagnosis = diagnose_logs(runtime.facade, settings, "precision", since=lower)
        window = fetch_log_slice(runtime.facade, settings, "precision", since=lower)
    finally:
        runtime.close()
    calls = [parse_qs(urlsplit(p).query) for p in requests if "/precision/logs?" in p]
    expected = str(int(datetime(2026, 12, 8, tzinfo=UTC).timestamp()))
    assert [q["since"] for q in calls] == [[expected], [expected]]
    assert [q["tail"] for q in calls] == [["2000"], ["50"]]
    assert diagnosis.data and diagnosis.data.scanned_lines == 2
    assert window.data and [row.content for row in window.data.lines] == ["ERROR boundary"]


def test_daemon_statuses_preserve_error_and_limit_retries(
    engine: tuple[Settings, list[str]],
) -> None:
    settings, requests = engine
    runtime = RuntimeManager(settings)
    with pytest.raises(RuntimeFailure) as denied:
        runtime.facade.inspect_container_raw("denied")
    assert denied.value.error.code == "PERMISSION_DENIED"
    assert "private detail" not in denied.value.error.model_dump_json()
    with pytest.raises(RuntimeFailure) as absent:
        runtime.facade.inspect_container_raw("lost")
    assert absent.value.error.code == "CONTAINER_NOT_FOUND"
    assert absent.value.error.did_you_mean == []
    with pytest.raises(RuntimeFailure) as close:
        runtime.facade.inspect_container_raw("web-ap")
    assert close.value.error.did_you_mean[0] == "web-api"
    for mistyped in ("0123456789ac", ENGINE_ID[:-1] + "0"):
        with pytest.raises(RuntimeFailure) as mistyped_id:
            runtime.facade.fetch_logs_raw(mistyped)
        assert mistyped_id.value.error.code == "CONTAINER_NOT_FOUND"
        assert mistyped_id.value.error.did_you_mean == [ENGINE_ID[:12]]
    assert all("/logs" not in request for request in requests)
    assert requests.count("/version") == 1
    runtime.close()


@pytest.mark.parametrize(
    "value", ("", "/", "//valid", "../else", "x/y", "x?tail=1", "x#y", "x%2Fy", "x\n")
)
def test_container_selection_precedes_every_targeted_rpc(value: str) -> None:
    facade = RuntimeManager(Settings()).facade
    with patch("docklens_mcp.runtime.manager.connect_docker") as connect:
        for method in (
            facade.inspect_container_raw,
            facade.fetch_logs_raw,
            facade.snapshot_stats_raw,
        ):
            with pytest.raises(RuntimeFailure) as failure:
                method(value)
            assert failure.value.error.code == "INVALID_ARGUMENT"
        connect.assert_not_called()


def test_tail_alignment_is_independent_of_http_chunk_boundaries() -> None:
    data = b"prefix\na\nbc\ndef\nfinal"
    for limit in range(1, len(data) + 2):
        start = max(0, len(data) - limit)
        if start and data[start - 1] != 10:
            newline = data.find(b"\n", start)
            start = newline + 1 if newline >= 0 else len(data)
        expected = data[start:], len(data) > limit
        for step in range(1, len(data) + 2):
            chunks = (data[i : i + step] for i in range(0, len(data), step))
            assert _bounded_tail(chunks, limit) == expected


def test_http_501_does_not_drop_healthy_connection_or_report_unreachable() -> None:
    from docker.errors import APIError

    resp = Mock(status_code=501, reason="Not Implemented")
    err_501 = APIError("configured logging driver does not support reading", response=resp)
    client = Mock()
    client.api.inspect_container.return_value = {"Config": {}}
    client.api.hooks = {"response": []}
    client.api.logs.side_effect = err_501
    runtime = RuntimeManager(Settings())
    with patch(
        "docklens_mcp.runtime.manager.connect_docker", return_value=(client, "unix:///docker.sock")
    ) as connect:
        with pytest.raises(APIError):
            runtime.facade.fetch_logs_raw("worker")
        assert connect.call_count == 1
        client.close.assert_not_called()
        runtime.close()
        client.close.assert_called_once_with()


def test_parallel_readonly_queries_overlap_without_serializing_on_lock() -> None:
    barrier = threading.Barrier(2, timeout=3)

    def concurrent_op(*_args: object, **_kwargs: object) -> list[dict[str, str]]:
        barrier.wait()
        return [{"Id": "ok"}]

    client = Mock()
    client.api.containers.side_effect = concurrent_op
    client.api.networks.side_effect = concurrent_op
    runtime = RuntimeManager(Settings())
    with (
        patch("docklens_mcp.runtime.manager.connect_docker", return_value=(client, "ssh://one")),
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        fut1 = pool.submit(runtime.facade.list_containers_raw)
        fut2 = pool.submit(runtime.facade.list_networks_raw)
        assert fut1.result(3) == [{"Id": "ok"}]
        assert fut2.result(3) == [{"Id": "ok"}]
    runtime.close()
    client.close.assert_called_once_with()


def test_docker_context_env_custom_config_tls_and_missing_explicit_socket(
    clean_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom_cfg = clean_home / "custom-docker-cfg"
    meta = custom_cfg / "contexts/meta/abc"
    meta.mkdir(parents=True)
    (meta / "meta.json").write_text(
        json.dumps({"Name": "staging", "Endpoints": {"docker": {"Host": "tcp://staging:2376"}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("DOCKER_CONFIG", str(custom_cfg))
    monkeypatch.setenv("DOCKER_CONTEXT", "staging")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(discovery, "_is_socket", lambda path: False)
    assert discovery.candidate_docker_urls() == ["tcp://staging:2376"]

    # TLS config is passed when DOCKER_TLS_VERIFY is enabled for tcp:// endpoints.
    (custom_cfg / "ca.pem").write_text("ca", encoding="utf-8")
    monkeypatch.setenv("DOCKER_TLS_VERIFY", "1")
    client = Mock()
    client.ping.return_value = True
    with patch("docklens_mcp.runtime.discovery.docker.DockerClient", return_value=client) as new:
        discovery.connect_docker(Settings())
    assert "tls" in new.call_args.kwargs

    # Missing explicit unix:// socket still surfaces in tried_endpoints when unreachable.
    monkeypatch.delenv("DOCKER_CONTEXT")
    missing = f"unix:///{clean_home.as_posix().lstrip('/')}/missing.sock"
    with pytest.raises(RuntimeFailure) as exc_info:
        discovery.connect_docker(Settings(docker_host=missing))
    assert exc_info.value.error.code == "RUNTIME_UNREACHABLE"
    assert exc_info.value.error.details == {"tried_endpoints": [missing]}


@pytest.mark.parametrize("verify", ["0", "false", "1", "yes"])
def test_nonempty_tls_verify_never_falls_back_to_http(
    verify: str, clean_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = "tcp://engine.example:2376"
    monkeypatch.setenv("DOCKER_TLS_VERIFY", verify)
    tls = discovery._tls_config(host)
    assert tls is not None and tls.verify is True and tls.cert is None
    assert discovery._tls_config("unix:///docker.sock") is None
    assert discovery._tls_config("ssh://worker") is None
    for filename in ("cert.pem", "key.pem", "ca.pem"):
        (clean_home / filename).touch()
    monkeypatch.setenv("DOCKER_CERT_PATH", str(clean_home))
    client = Mock()
    client.ping.side_effect = SSLError("sensitive certificate path")
    with (
        patch.object(discovery, "candidate_docker_urls", return_value=[host, "unix:///other"]),
        patch("docklens_mcp.runtime.discovery.docker.DockerClient", return_value=client) as new,
        pytest.raises(RuntimeFailure) as failure,
    ):
        discovery.connect_docker(Settings())
    tls = new.call_args.kwargs["tls"]
    assert tls.verify is True and tls.ca_cert == str(clean_home / "ca.pem")
    assert tls.cert == (str(clean_home / "cert.pem"), str(clean_home / "key.pem"))
    assert new.call_count == 1
    assert failure.value.error.details == {"tried_endpoints": [host]}
    assert "TLS" in failure.value.error.message
    assert "sensitive" not in failure.value.error.model_dump_json()
    client.close.assert_called_once_with()


@pytest.mark.parametrize("skip_verify", [True, False])
def test_named_context_owns_its_tls_material_and_overrides_docker_host(
    skip_verify: bool, clean_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = "tcp://staging.example:2376"
    meta = clean_home / "contexts/meta/staging/meta.json"
    tls_dir = clean_home / "contexts/tls/staging/docker"
    meta.parent.mkdir(parents=True)
    tls_dir.mkdir(parents=True)
    endpoint = {"Host": host, "SkipTLSVerify": skip_verify}
    meta.write_text(json.dumps({"Name": "staging", "Endpoints": {"docker": endpoint}}))
    for filename in ("cert.pem", "key.pem", "ca.pem"):
        (tls_dir / filename).touch()
        (clean_home / filename).touch()
    monkeypatch.setenv("DOCKER_CONFIG", str(clean_home))
    monkeypatch.setenv("DOCKER_CERT_PATH", str(clean_home))
    monkeypatch.setenv("DOCKER_CONTEXT", "staging")
    monkeypatch.setenv("DOCKER_HOST", "tcp://unrelated.example:2375")
    monkeypatch.setattr(discovery, "_is_socket", lambda path: True)
    assert discovery.candidate_docker_urls() == [host]
    assert discovery.candidate_docker_urls(Settings(docker_host="ssh://override")) == [
        "ssh://override",
        host,
    ]
    with patch("docklens_mcp.runtime.discovery.docker.DockerClient") as new:
        _client, chosen = discovery.connect_docker(Settings(docker_host=host))
        tls = new.call_args.kwargs["tls"]
    assert chosen == host
    assert tls.verify is not skip_verify
    assert tls.ca_cert == str(tls_dir / "ca.pem")
    assert tls.cert == (str(tls_dir / "cert.pem"), str(tls_dir / "key.pem"))
    monkeypatch.setenv("DOCKER_TLS_VERIFY", "false")
    forced = discovery._tls_config(discovery.candidate_docker_urls()[0])
    assert forced is not None and forced.verify is True

    (tls_dir / "key.pem").unlink()
    with (
        patch("docklens_mcp.runtime.discovery.docker.DockerClient") as new,
        pytest.raises(RuntimeFailure) as failure,
    ):
        discovery.connect_docker(Settings())
    new.assert_not_called()
    assert failure.value.error.details == {"tried_endpoints": [host]}
    assert str(clean_home) not in failure.value.error.model_dump_json()


def test_unknown_explicit_context_cannot_select_an_unrelated_daemon(
    clean_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOCKER_CONTEXT", "missing")
    monkeypatch.setenv("DOCKER_HOST", "tcp://unrelated.example:2375")
    monkeypatch.setattr(discovery, "_is_socket", lambda path: True)
    assert discovery.candidate_docker_urls() == []
    with (
        patch("docklens_mcp.runtime.discovery.docker.DockerClient") as new,
        pytest.raises(RuntimeFailure),
    ):
        discovery.connect_docker(Settings())
    new.assert_not_called()


def test_empty_verification_is_not_nonempty_and_explicit_tls_uses_https(
    clean_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = "tcp://engine.example:2376"
    monkeypatch.setenv("DOCKER_TLS_VERIFY", "")
    assert discovery._tls_config(host) is None
    monkeypatch.setenv("DOCKER_TLS", "1")
    assert discovery._tls_config(host) is not None
    client = Mock()
    client.ping.return_value = False
    with (
        patch.object(discovery, "candidate_docker_urls", return_value=[host, "ssh://other"]),
        patch("docklens_mcp.runtime.discovery.docker.DockerClient", return_value=client) as new,
        pytest.raises(RuntimeFailure),
    ):
        discovery.connect_docker(Settings())
    assert new.call_count == 1
    client.close.assert_called_once_with()
