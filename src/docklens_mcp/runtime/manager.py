"""Own the synchronous client, allow concurrent reads, and retry a lost connection once."""

from __future__ import annotations

import difflib
import string
import threading
from collections.abc import Callable
from contextlib import suppress
from typing import TypeVar

from docker.client import DockerClient
from docker.errors import APIError, DockerException

from docklens_mcp.config import Settings
from docklens_mcp.pipeline.sanitizer import sanitize_line
from docklens_mcp.runtime.discovery import _close, _failure, _transport_code, connect_docker
from docklens_mcp.runtime.facade import ReadOnlyDockerFacade, RuntimeFailure, _ManagedFacade
from docklens_mcp.schemas import ErrorPayload

T = TypeVar("T")


class _ConnectionSlot:
    __slots__ = ("client", "closed", "closed_event", "dropped", "endpoint", "refs")

    def __init__(self, client: DockerClient, endpoint: str) -> None:
        self.client = client
        self.endpoint = endpoint
        self.refs = 0
        self.dropped = False
        self.closed = False
        self.closed_event = threading.Event()


class RuntimeManager:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._cond = threading.Condition()
        self._slot: _ConnectionSlot | None = None
        self._connecting = False
        self._closed = False
        self.facade: ReadOnlyDockerFacade = _ManagedFacade(self)

    def _acquire(self) -> _ConnectionSlot:
        while True:
            with self._cond:
                while self._connecting and not self._closed:
                    self._cond.wait()
                if self._closed:
                    raise _failure("RUNTIME_UNREACHABLE", None, [])
                if self._slot is not None:
                    self._slot.refs += 1
                    return self._slot
                self._connecting = True
            try:
                client, endpoint = connect_docker(self._settings)
            except BaseException:
                with self._cond:
                    self._connecting = False
                    self._cond.notify_all()
                raise
            close_immediately = False
            with self._cond:
                self._connecting = False
                if self._closed:
                    close_immediately = True
                    self._cond.notify_all()
                else:
                    slot = _ConnectionSlot(client, endpoint)
                    slot.refs = 1
                    self._slot = slot
                    self._cond.notify_all()
                    return slot
            if close_immediately:
                _close(client)
                raise _failure("RUNTIME_UNREACHABLE", None, [])

    def _release(self, slot: _ConnectionSlot, *, drop: bool = False) -> None:
        should_close = False
        with self._cond:
            if drop:
                slot.dropped = True
                if self._slot is slot:
                    self._slot = None
            slot.refs -= 1
            if slot.refs == 0:
                if slot.dropped and not slot.closed:
                    slot.closed = True
                    should_close = True
                self._cond.notify_all()
        if should_close:
            try:
                _close(slot.client)
            finally:
                slot.closed_event.set()

    def _endpoint(self) -> str:
        slot = self._acquire()
        try:
            return slot.endpoint
        finally:
            self._release(slot)

    def _missing(self, target: str) -> RuntimeFailure:
        choices: dict[str, str] = {}
        query = target.lower() if all(c in string.hexdigits for c in target) else target
        with suppress(RuntimeFailure, OSError, DockerException):
            for row in self.facade.list_containers_raw(all_containers=True):
                for name in row.get("Names") or []:
                    if isinstance(name, str):
                        choices[name.lstrip("/")] = name.lstrip("/")
                ident = row.get("Id")
                if isinstance(ident, str) and ident:
                    # Compare similar lengths for mistyped full IDs. Display the short ID.
                    choices[ident[: max(12, len(target))]] = ident[:12]
        suggestions = difflib.get_close_matches(query, sorted(choices), n=3, cutoff=0.4)
        return RuntimeFailure(
            ErrorPayload(
                code="CONTAINER_NOT_FOUND",
                message="Container name or ID not found.",
                remediation="Use list_stacks_overview to choose an existing name or ID.",
                did_you_mean=[
                    sanitize_line(choices[n], self._settings.extra_redact_keys) for n in suggestions
                ],
            )
        )

    def _run(self, task: Callable[[DockerClient], T], target: str | None = None) -> T:
        retry = True
        while True:
            slot = self._acquire()
            released = False
            drop = False
            try:
                return task(slot.client)
            except (OSError, DockerException) as exc:
                if isinstance(exc, APIError) and exc.status_code:
                    if exc.status_code == 404 and target is not None:
                        self._release(slot)
                        released = True
                        raise self._missing(target) from exc
                    if exc.status_code == 403:
                        raise _failure("PERMISSION_DENIED", slot.endpoint, [slot.endpoint]) from exc
                    if exc.status_code in {408, 504}:
                        raise _failure("DAEMON_TIMEOUT", slot.endpoint, [slot.endpoint]) from exc
                    # Daemon HTTP responses (e.g. 400, 409, 500, 501 unsupported log driver)
                    # prove the runtime is reachable; only gateway errors warrant reconnecting.
                    if exc.status_code not in {502, 503}:
                        raise
                code = _transport_code(exc)
                if code == "RUNTIME_UNREACHABLE":
                    drop = True
                    if retry:
                        retry = False
                        continue
                raise _failure(code, slot.endpoint, [slot.endpoint]) from exc
            finally:
                if not released:
                    self._release(slot, drop=drop)

    def close(self) -> None:
        should_close = False
        with self._cond:
            self._closed = True
            slot = self._slot
            if slot is not None:
                slot.dropped = True
                self._slot = None
                if slot.refs == 0 and not slot.closed:
                    slot.closed = True
                    should_close = True
            while self._connecting:
                self._cond.wait()
        if slot is not None:
            if should_close:
                try:
                    _close(slot.client)
                finally:
                    slot.closed_event.set()
            else:
                slot.closed_event.wait()
