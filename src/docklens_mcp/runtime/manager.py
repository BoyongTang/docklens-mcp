"""Own the synchronous client, serialize its use, and retry a lost connection once."""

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


class RuntimeManager:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._lock = threading.RLock()
        self._connection: tuple[DockerClient, str] | None = None
        self._closed = False
        self.facade: ReadOnlyDockerFacade = _ManagedFacade(self)

    def _get(self) -> tuple[DockerClient, str]:
        if self._closed:
            raise _failure("RUNTIME_UNREACHABLE", None, [])
        if self._connection is None:
            self._connection = connect_docker(self._settings)
        return self._connection

    def _endpoint(self) -> str:
        with self._lock:
            return self._get()[1]

    def _drop(self) -> None:
        if self._connection is not None:
            client, _ = self._connection
            self._connection = None
            _close(client)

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
        with self._lock:
            retry = True
            while True:
                client, endpoint = self._get()
                try:
                    return task(client)
                except (OSError, DockerException) as exc:
                    if isinstance(exc, APIError):
                        if exc.status_code == 404 and target is not None:
                            raise self._missing(target) from exc
                        # Other client-side HTTP errors are not connection failures.
                        if (
                            exc.status_code
                            and 400 <= exc.status_code < 500
                            and exc.status_code != 403
                        ):
                            raise
                    code = _transport_code(exc)
                    if code == "RUNTIME_UNREACHABLE":
                        self._drop()
                        if retry:
                            retry = False
                            continue
                    raise _failure(code, endpoint, [endpoint]) from exc

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._drop()
