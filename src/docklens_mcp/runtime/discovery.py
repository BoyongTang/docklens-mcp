"""Ordered discovery and bounded connection probes for local Docker-compatible engines."""

from __future__ import annotations

import json
import os
import ssl
import stat
import sys
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit

import docker
import docker.tls
from docker.client import DockerClient
from docker.errors import APIError, DockerException
from pydantic import ValidationError
from requests.exceptions import SSLError, Timeout
from urllib3.exceptions import TimeoutError as HTTPTimeout

from docklens_mcp.config import Settings
from docklens_mcp.pipeline.sanitizer import sanitize_line
from docklens_mcp.runtime.facade import RuntimeFailure
from docklens_mcp.schemas import ErrorCode, ErrorPayload


def _is_socket(path: Path) -> bool:
    try:
        return path.exists() and stat.S_ISSOCK(path.stat().st_mode)
    except OSError:
        return False


def _docker_config_dir() -> Path:
    configured = os.getenv("DOCKER_CONFIG")
    return Path(configured) if configured else Path.home() / ".docker"


def _named_context() -> bool:
    return os.getenv("DOCKER_CONTEXT") not in (None, "", "default")


class _ContextHost(str):
    """A candidate URL with the TLS policy from the same context snapshot."""

    cert_dir: Path
    skip_verify: bool

    def __new__(cls, host: str, cert_dir: Path, skip_verify: bool) -> Self:
        url = super().__new__(cls, host)
        url.cert_dir = cert_dir
        url.skip_verify = skip_verify
        return url


def _context_host() -> _ContextHost | None:
    root = _docker_config_dir()
    try:
        name: object = os.getenv("DOCKER_CONTEXT")
        if not isinstance(name, str) or not name:
            config = json.loads((root / "config.json").read_text(encoding="utf-8"))
            name = config.get("currentContext") if isinstance(config, dict) else None
        if not isinstance(name, str) or not name or name == "default":
            return None
        for path in sorted((root / "contexts/meta").glob("*/meta.json")):
            try:
                meta = json.loads(path.read_text(encoding="utf-8"))
                if meta["Name"] == name:
                    endpoint = meta["Endpoints"]["docker"]
                    host = endpoint["Host"]
                    if isinstance(host, str) and host:
                        cert_dir = root / "contexts/tls" / path.parent.name / "docker"
                        return _ContextHost(host, cert_dir, endpoint.get("SkipTLSVerify") is True)
            except (OSError, ValueError, KeyError, TypeError):
                continue
    except (OSError, ValueError):
        pass
    return None


def _tls_config(url: str) -> docker.tls.TLSConfig | None:
    if urlsplit(url).scheme != "tcp":
        return None
    # Docker treats even "0" and "false" as enabling verification.
    verify = bool(os.getenv("DOCKER_TLS_VERIFY"))
    use_tls = verify or bool(os.getenv("DOCKER_TLS"))
    if isinstance(url, _ContextHost):
        # Never forward the default client's key pair to an unrelated named context.
        cert_dir = url.cert_dir
        try:
            cert_dir.stat()
        except FileNotFoundError:
            if not use_tls and not url.skip_verify:
                return None
        verify = verify or not url.skip_verify
    else:
        cert_env = os.getenv("DOCKER_CERT_PATH")
        if not use_tls and not cert_env:
            return None
        cert_dir = Path(cert_env) if cert_env else _docker_config_dir()
    cert, key, ca = cert_dir / "cert.pem", cert_dir / "key.pem", cert_dir / "ca.pem"
    # Let the SDK reject incomplete certificate pairs before any network request.
    client_cert = (str(cert), str(key)) if cert.is_file() or key.is_file() else None
    ca_cert = str(ca) if ca.is_file() else None
    return docker.tls.TLSConfig(client_cert=client_cert, ca_cert=ca_cert, verify=verify)


def candidate_docker_urls(settings: Settings | None = None) -> list[str]:
    config = settings if settings is not None else Settings.from_env()
    context = _context_host()
    explicit = _named_context()
    candidates: list[str | None] = [config.docker_host]
    if explicit:
        # A named context is an explicit selection, not a hint to try another daemon.
        candidates.append(context)
    else:
        candidates.extend((os.getenv("DOCKER_HOST"), context))
    if not explicit and sys.platform == "win32":
        candidates.extend(
            ("npipe:////./pipe/docker_engine", "npipe:////./pipe/dockerDesktopLinuxEngine")
        )
    elif not explicit:
        home = Path.home()
        sockets: list[Path] = []
        if sys.platform == "darwin":
            sockets.extend(
                (
                    home / ".orbstack/run/docker.sock",
                    home / ".docker/run/docker.sock",
                    home / ".colima/default/docker.sock",
                )
            )
            sockets.extend(sorted((home / ".colima").glob("*/docker.sock")))
            podman = home / ".local/share/containers/podman/machine"
            sockets.extend((home / ".rd/docker.sock", podman / "podman.sock"))
            sockets.extend(sorted(podman.glob("*/podman.sock")))
            temp_dir = os.getenv("TMPDIR")
            if temp_dir:
                sockets.extend(sorted((Path(temp_dir) / "podman").glob("*-api.sock")))
        else:
            runtime = os.getenv("XDG_RUNTIME_DIR")
            if not runtime and hasattr(os, "getuid"):
                runtime = f"/run/user/{os.getuid()}"
            if runtime:
                sockets.extend(
                    (Path(runtime) / "docker.sock", Path(runtime) / "podman/podman.sock")
                )
            sockets.append(home / ".docker/desktop/docker.sock")
            sockets.append(home / ".rd/docker.sock")
        sockets.append(Path("/var/run/docker.sock"))
        if sys.platform != "darwin":
            sockets.append(Path("/run/podman/podman.sock"))
        candidates.extend(f"unix:///{sock.as_posix().lstrip('/')}" for sock in sockets)

    result: list[str] = []
    for url in candidates:
        if not url or url in result:
            continue
        try:
            Settings(docker_host=url)
        except ValidationError:
            continue
        if url.startswith("unix://") and not _is_socket(Path(urlsplit(url).path)):
            continue
        # Deduplication must not strip the context TLS policy on an identical URI.
        result.append(context if context is not None and url == context else url)
    return result


def _safe_endpoint(uri: str, settings: Settings) -> str:
    parts = urlsplit(uri)
    authority = parts.netloc.rsplit("@", 1)[-1]
    return sanitize_line(f"{parts.scheme}://{authority}{parts.path}", settings.extra_redact_keys)


def _causes(exc: BaseException) -> Iterator[BaseException]:
    # requests/urllib3 can nest OS and timeout errors inside ProtocolError.args.
    pending = [exc]
    visited: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in visited:
            continue
        visited.add(id(current))
        yield current
        for item in (
            current.__cause__,
            current.__context__,
            getattr(current, "reason", None),
            *current.args,
        ):
            if isinstance(item, BaseException):
                pending.append(item)


def _transport_code(exc: Exception) -> ErrorCode:
    for cause in _causes(exc):
        if (
            isinstance(cause, PermissionError)
            or isinstance(cause, APIError)
            and cause.status_code == 403
        ):
            return "PERMISSION_DENIED"
        if isinstance(cause, (Timeout, TimeoutError, HTTPTimeout)):
            return "DAEMON_TIMEOUT"
    # Some socket adapters stringify the original OS failure.
    if "permission denied" in str(exc).lower() or "access is denied" in str(exc).lower():
        return "PERMISSION_DENIED"
    return "RUNTIME_UNREACHABLE"


def _failure(code: ErrorCode, endpoint: str | None, tried: list[str]) -> RuntimeFailure:
    if code == "PERMISSION_DENIED":
        payload = ErrorPayload(
            code=code,
            message="Permission denied accessing the Docker daemon.",
            remediation="Check the docker group or socket access permissions.",
            details={"endpoint": endpoint},
        )
    elif code == "DAEMON_TIMEOUT":
        payload = ErrorPayload(
            code=code,
            message="The Docker daemon request timed out.",
            remediation="Narrow since or reduce tail_scan_limit.",
        )
    else:
        payload = ErrorPayload(
            code="RUNTIME_UNREACHABLE",
            message="No reachable container runtime.",
            remediation="Start OrbStack, Docker Desktop or Colima, or set DOCKLENS_DOCKER_HOST.",
            details={"tried_endpoints": tried},
        )
    return RuntimeFailure(payload)


def _close(client: DockerClient) -> None:
    with suppress(OSError, DockerException):
        client.close()


def _tls_failure(tried: list[str]) -> RuntimeFailure:
    return RuntimeFailure(
        ErrorPayload(
            code="RUNTIME_UNREACHABLE",
            message="Docker TLS setup or certificate validation failed.",
            remediation="Check the selected Docker context, CA certificate and client key pair.",
            details={"tried_endpoints": tried},
        )
    )


def connect_docker(settings: Settings) -> tuple[DockerClient, str]:
    tried: list[str] = []
    denied: str | None = None
    timed_out = False
    for url in candidate_docker_urls(settings):
        endpoint = _safe_endpoint(url, settings)
        tried.append(endpoint)
        client: DockerClient | None = None
        try:
            tls = _tls_config(url)
        except (OSError, DockerException) as exc:
            raise _tls_failure(tried) from exc
        try:
            kwargs: dict[str, object] = {"base_url": str(url), "timeout": settings.timeout_sec}
            if tls is not None:
                kwargs["tls"] = tls
            client = docker.DockerClient(**kwargs)
            if client.ping():
                return client, endpoint
        except (OSError, DockerException) as exc:
            code = _transport_code(exc)
            if code == "PERMISSION_DENIED":
                denied = endpoint
            if code == "DAEMON_TIMEOUT":
                timed_out = True
            if tls is not None and any(
                isinstance(cause, (ssl.SSLError, SSLError, docker.errors.TLSParameterError))
                for cause in _causes(exc)
            ):
                if client is not None:
                    _close(client)
                raise _tls_failure(tried) from exc
        if client is not None:
            _close(client)
        if tls is not None:
            break
    if not tried:
        named = _named_context()
        for configured in (
            settings.docker_host,
            _context_host() if named else os.getenv("DOCKER_HOST"),
        ):
            if not configured:
                continue
            try:
                Settings(docker_host=configured)
            except ValidationError:
                continue
            safe = _safe_endpoint(configured, settings)
            if safe not in tried:
                tried.append(safe)
    code = (
        "PERMISSION_DENIED" if denied else "DAEMON_TIMEOUT" if timed_out else "RUNTIME_UNREACHABLE"
    )
    raise _failure(code, denied, tried)
