"""The only container capabilities available to the diagnostic layer."""

from __future__ import annotations

import re
import struct
import threading
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import datetime
from functools import wraps
from io import BytesIO
from typing import Any, ParamSpec, Protocol, TypeVar, cast
from urllib.parse import urlsplit

from docker.client import DockerClient
from docker.errors import APIError, InvalidVersion
from requests import Response

from docklens_mcp.schemas import ErrorPayload

T = TypeVar("T")
P = ParamSpec("P")
_Raw = dict[str, Any]


class RuntimeFailure(Exception):
    def __init__(self, error: ErrorPayload) -> None:
        super().__init__(error.message)
        self.error = error


class ReadOnlyDockerFacade(Protocol):
    @property
    def runtime_endpoint(self) -> str: ...
    def list_containers_raw(self, all_containers: bool = True) -> list[_Raw]: ...
    def inspect_container_raw(self, container: str) -> _Raw: ...
    def fetch_logs_raw(
        self,
        container: str,
        *,
        since: datetime | int | None = None,
        until: datetime | int | None = None,
        tail: int | None = None,
        max_bytes: int = 4_194_304,
    ) -> tuple[bytes, bool]: ...
    def snapshot_stats_raw(self, container: str) -> _Raw: ...
    def list_networks_raw(self) -> list[_Raw]: ...


def _container_reference(value: str) -> str:
    name = value.removeprefix("/")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name):
        raise RuntimeFailure(
            ErrorPayload(
                code="INVALID_ARGUMENT",
                message="Invalid container name or ID.",
                remediation="Supply a Docker container name or short ID from list_stacks_overview.",
            )
        )
    return name


class _Owner(Protocol):
    def _diagnose(self, operation: Callable[[], T]) -> T: ...
    def _run(self, task: Callable[[DockerClient], T], target: str | None = None) -> T: ...
    def _endpoint(self) -> str: ...


def _payloads(chunks: Iterator[bytes], tty: bool) -> Iterator[bytes]:
    """Strip the Docker 8-byte stdout/stderr headers without buffering frame payloads."""
    if tty:
        yield from chunks
        return
    header = bytearray()
    remaining = 0
    for chunk in chunks:
        offset = 0
        while offset < len(chunk):
            if not remaining:
                size = min(8 - len(header), len(chunk) - offset)
                header.extend(chunk[offset : offset + size])
                offset += size
                if len(header) == 8:
                    remaining = struct.unpack_from(">I", header, 4)[0]
                    header.clear()
                continue
            size = min(remaining, len(chunk) - offset)
            yield chunk[offset : offset + size]
            offset += size
            remaining -= size
    if remaining or header:
        raise ConnectionError("Incomplete Docker logs response")


def _bounded_tail(chunks: Iterator[bytes], limit: int) -> tuple[bytes, bool]:
    # One preceding byte distinguishes an intact first line from a partial line.
    capacity = limit + 1
    window = BytesIO()
    for chunk in chunks:
        if len(chunk) >= capacity:
            window.seek(0)
            chunk = chunk[-capacity:]
        available = capacity - window.tell()
        window.write(chunk[:available])
        if len(chunk) >= available:
            window.seek(0)
            window.write(chunk[available:])
    data = window.getvalue()
    if len(data) <= limit:
        return data, False
    # At capacity the cursor points at the oldest byte in the ring.
    pivot = window.tell()
    if pivot:
        data = data[pivot:] + data[:pivot]
    if data[:1] == b"\n":
        return data[1:], True
    newline = data.find(b"\n", 1)
    return (data[newline + 1 :] if newline >= 0 else b""), True


class _LogWindow(Exception):
    """Signal successful collection before requests buffers the HTTP response."""

    def __init__(self, window: tuple[bytes, bool]) -> None:
        self.window = window


class _ManagedFacade:
    def __init__(self, owner: _Owner) -> None:
        self._owner = owner
        self._hook_lock = threading.Lock()
        self._active_hooks: Counter[int] = Counter()
        self._log_capture = threading.local()

    def _dispatch_log_hook(self, response: Response, **kwargs: object) -> None:
        handler: Callable[..., None] | None = getattr(self._log_capture, "handler", None)
        if handler is not None:
            handler(response, **kwargs)

    @property
    def runtime_endpoint(self) -> str:
        return self._owner._endpoint()

    def list_containers_raw(self, all_containers: bool = True) -> list[_Raw]:
        return self._owner._run(lambda c: cast(list[_Raw], c.api.containers(all=all_containers)))

    def inspect_container_raw(self, container: str) -> _Raw:
        container = _container_reference(container)
        return self._owner._run(lambda c: cast(_Raw, c.api.inspect_container(container)), container)

    def fetch_logs_raw(
        self,
        container: str,
        *,
        since: datetime | int | None = None,
        until: datetime | int | None = None,
        tail: int | None = None,
        max_bytes: int = 4_194_304,
    ) -> tuple[bytes, bool]:
        container = _container_reference(container)
        if max_bytes < 1:
            raise ValueError("max_bytes must be positive")

        def fetch(client: DockerClient) -> tuple[bytes, bool]:
            api = client.api
            inspected = api.inspect_container(container)
            tty = bool((inspected.get("Config") or {}).get("Tty"))

            def capture(response: Response, **_kwargs: object) -> None:
                if not response.ok or not urlsplit(response.url).path.endswith("/logs"):
                    return
                # SDK logs(stream=False) requests a bounded snapshot but normally
                # materializes the entire response before returning. Its Session
                # hook runs before buffering, with the socket timeout still active.
                with response:
                    chunks = response.iter_content(chunk_size=min(max_bytes, 65536))
                    window = _bounded_tail(_payloads(iter(chunks), tty), max_bytes)
                raise _LogWindow(window)

            hooks = api.hooks["response"]
            hooks_key = id(hooks)
            with self._hook_lock:
                self._log_capture.handler = capture
                if self._active_hooks[hooks_key] == 0:
                    hooks.append(self._dispatch_log_hook)
                self._active_hooks[hooks_key] += 1
            try:
                raw = api.logs(
                    container,
                    stdout=True,
                    stderr=True,
                    stream=False,
                    timestamps=True,
                    follow=False,
                    since=since,
                    until=until,
                    tail=tail,
                )
            except _LogWindow as done:
                return done.window
            finally:
                with self._hook_lock:
                    self._log_capture.handler = None
                    self._active_hooks[hooks_key] -= 1
                    if self._active_hooks[hooks_key] == 0:
                        del self._active_hooks[hooks_key]
                        hooks.remove(self._dispatch_log_hook)
            # SDK-compatible in-memory adapters may return bytes directly.
            return _bounded_tail(iter((raw,)), max_bytes)

        return self._owner._run(fetch, container)

    def snapshot_stats_raw(self, container: str) -> _Raw:
        container = _container_reference(container)

        def stats(client: DockerClient) -> _Raw:
            try:
                return cast(_Raw, client.api.stats(container, stream=False, one_shot=True))
            except InvalidVersion:
                return cast(_Raw, client.api.stats(container, stream=False))

        return self._owner._run(stats, container)

    def list_networks_raw(self) -> list[_Raw]:
        return self._owner._run(lambda c: cast(list[_Raw], c.api.networks()))


def _consistent_read(analyze: Callable[P, T]) -> Callable[P, T]:
    """Keep the read scope private to the runtime, with no extra Docker capabilities."""

    @wraps(analyze)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
        facade = args[0] if args else kwargs.get("facade")
        if not isinstance(facade, _ManagedFacade):
            return analyze(*args, **kwargs)
        try:
            return facade._owner._diagnose(lambda: analyze(*args, **kwargs))
        except APIError as exc:
            detail = str(exc.explanation or exc.args).lower()
            if (
                exc.status_code not in {400, 500, 501}
                or "logging driver" not in detail
                or not any(
                    s in detail for s in ("does not support", "not supported", "unsupported")
                )
            ):
                raise
            raise RuntimeFailure(
                ErrorPayload(
                    code="INTERNAL_ERROR",
                    message="The configured logging driver does not support Docker log reads.",
                    remediation="Check the container's configured log destination.",
                )
            ) from exc

    return wrapped
