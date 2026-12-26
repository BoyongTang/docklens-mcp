"""Own the synchronous client, allow concurrent reads, and retry a lost connection once."""

from __future__ import annotations

import difflib
import string
import threading
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import TypeVar

from docker.client import DockerClient
from docker.errors import APIError, DockerException

from docklens_mcp.config import Settings
from docklens_mcp.pipeline.sanitizer import sanitize_line
from docklens_mcp.runtime.discovery import _close, _failure, _transport_code, connect_docker
from docklens_mcp.runtime.facade import ReadOnlyDockerFacade, RuntimeFailure, _ManagedFacade
from docklens_mcp.schemas import ErrorPayload

T = TypeVar("T")


@dataclass(eq=False, slots=True)
class _ConnectionSlot:
    client: DockerClient
    endpoint: str
    refs: int = 1


@dataclass(slots=True)
class _Read:
    slot: _ConnectionSlot | None = None
    drop: bool = False


class RuntimeManager:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._cond = threading.Condition()
        self._slot: _ConnectionSlot | None = None
        # Includes replaced clients until their final reader AND close() have finished.
        self._live: set[_ConnectionSlot] = set()
        self._connecting = False
        self._closed = False
        self._local = threading.local()
        self.facade: ReadOnlyDockerFacade = _ManagedFacade(self)

    def _acquire(self) -> _ConnectionSlot:
        with self._cond:
            self._cond.wait_for(lambda: not self._connecting or self._closed)
            if self._closed:
                raise _failure("RUNTIME_UNREACHABLE", None, [])
            if self._slot is not None:
                self._slot.refs += 1
                return self._slot
            self._connecting = True
        try:
            slot = _ConnectionSlot(*connect_docker(self._settings))
        except BaseException:
            with self._cond:
                self._connecting = False
                self._cond.notify_all()
            raise
        with self._cond:
            self._connecting = False
            self._live.add(slot)
            self._cond.notify_all()
            if not self._closed:
                self._slot = slot
                return slot
        self._release(slot)
        raise _failure("RUNTIME_UNREACHABLE", None, [])

    def _dispose(self, slot: _ConnectionSlot) -> None:
        try:
            _close(slot.client)
        finally:
            with self._cond:
                self._live.remove(slot)
                self._cond.notify_all()

    def _release(self, slot: _ConnectionSlot, *, drop: bool = False) -> None:
        with self._cond:
            if drop and self._slot is slot:
                self._slot = None
            slot.refs -= 1
            retire = slot.refs == 0 and self._slot is not slot
        if retire:
            self._dispose(slot)

    def _diagnose(self, operation: Callable[[], T]) -> T:
        # An analyzer runs synchronously on one AnyIO worker. Retain its first client
        # through the final metadata read. Retry the whole read, never a partial result.
        if getattr(self._local, "read", None) is not None:
            return operation()
        retry = True
        while True:
            read = _Read()
            self._local.read = read
            try:
                return operation()
            except RuntimeFailure as exc:
                if not retry or not read.drop or exc.error.code != "RUNTIME_UNREACHABLE":
                    raise
                retry = False
            finally:
                del self._local.read
                if read.slot is not None:
                    self._release(read.slot, drop=read.drop)

    def _endpoint(self) -> str:
        read: _Read | None = getattr(self._local, "read", None)
        if read is None:
            return self._diagnose(self._endpoint)
        if read.slot is None:
            read.slot = self._acquire()
        return read.slot.endpoint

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
        read: _Read | None = getattr(self._local, "read", None)
        if read is None:
            return self._diagnose(lambda: self._run(task, target))
        if read.slot is None:
            read.slot = self._acquire()
        slot = read.slot
        try:
            return task(slot.client)
        except (OSError, DockerException) as exc:
            if isinstance(exc, APIError) and exc.status_code:
                if exc.status_code == 404 and target is not None:
                    raise self._missing(target) from exc
                if exc.status_code == 403:
                    raise _failure("PERMISSION_DENIED", slot.endpoint, [slot.endpoint]) from exc
                if exc.status_code in {408, 504}:
                    raise _failure("DAEMON_TIMEOUT", slot.endpoint, [slot.endpoint]) from exc
                # A daemon error is not a lost connection. Only retry gateway errors.
                if exc.status_code not in {502, 503}:
                    raise
            code = _transport_code(exc)
            if code == "RUNTIME_UNREACHABLE":
                read.drop = True
            raise _failure(code, slot.endpoint, [slot.endpoint]) from exc

    def close(self) -> None:
        with self._cond:
            self._closed = True
            slot, self._slot = self._slot, None
            idle = slot is not None and slot.refs == 0
            self._cond.notify_all()
        if slot is not None and idle:
            self._dispose(slot)
        with self._cond:
            self._cond.wait_for(lambda: not self._connecting and not self._live)
