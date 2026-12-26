"""A diagnostic must see a single daemon even if another worker reconnects."""

import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import pytest
from docker.errors import APIError

from docklens_mcp import server
from docklens_mcp.analyzers.logs import diagnose_logs, fetch_log_slice
from docklens_mcp.analyzers.overview import list_stacks_overview
from docklens_mcp.config import Settings
from docklens_mcp.runtime.facade import RuntimeFailure
from docklens_mcp.runtime.manager import RuntimeManager
from docklens_mcp.schemas import InvalidArgument

CONNECT = "docklens_mcp.runtime.manager.connect_docker"


def test_replaced_reader_keeps_endpoint_and_shutdown_drains_both_clients() -> None:
    first, second = Mock(), Mock()
    started, release, newer_closed = threading.Event(), threading.Event(), threading.Event()

    def delayed(*args: object, **kwargs: object) -> bytes:
        started.set()
        assert release.wait(5)
        return b"from-a\n"

    first.api.hooks = {"response": []}
    first.api.logs.side_effect = delayed
    first.api.networks.side_effect = ConnectionResetError()
    second.api.networks.return_value = [{"Name": "net-b"}]
    second.close.side_effect = newer_closed.set
    manager = RuntimeManager(Settings())
    with (
        patch(CONNECT, side_effect=[(first, "ssh://a"), (second, "ssh://b")]),
        ThreadPoolExecutor(max_workers=3) as pool,
    ):
        old = pool.submit(fetch_log_slice, manager.facade, Settings(), "worker")
        try:
            assert started.wait(3)
            assert manager.facade.list_networks_raw() == [{"Name": "net-b"}]
            assert manager.facade.runtime_endpoint == "ssh://b"
            closing = pool.submit(manager.close)
            assert newer_closed.wait(3)
            concurrent_close = pool.submit(manager.close)
            with pytest.raises(TimeoutError):
                concurrent_close.result(0.1)
            assert not closing.done()
            first.close.assert_not_called()
        finally:
            release.set()
        result = old.result(3)
        assert result.data and result.data.lines[0].content == "from-a"
        assert result.meta.runtime_endpoint == "ssh://a"
        closing.result(3)
        concurrent_close.result(3)
    first.close.assert_called_once_with()
    second.close.assert_called_once_with()


def test_retry_restarts_from_listing_and_preserves_keyword_calls() -> None:
    first, second = Mock(), Mock()
    first.api.containers.return_value = [{"Id": "aa", "Names": ["/from-a"], "State": "exited"}]
    first.api.inspect_container.side_effect = ConnectionResetError()
    second.api.containers.return_value = [{"Id": "bb", "Names": ["/from-b"], "State": "exited"}]
    second.api.inspect_container.return_value = {"State": {"Status": "exited", "ExitCode": 1}}
    manager = RuntimeManager(Settings())
    with patch(CONNECT, side_effect=[(first, "ssh://a"), (second, "ssh://b")]) as connect:
        with pytest.raises(InvalidArgument):
            diagnose_logs(manager.facade, Settings(), "worker", since="yesterday")
        connect.assert_not_called()
        result = list_stacks_overview(facade=manager.facade, settings=Settings())
        assert connect.call_count == 2
        assert result.data and result.data.stacks[0].containers[0].name == "from-b"
        assert result.meta.runtime_endpoint == "ssh://b"
        assert "from-a" not in result.model_dump_json()
        first.api.inspect_container.assert_called_once_with("aa")
        second.api.inspect_container.assert_called_once_with("bb")
        manager.close()


def test_whole_diagnostic_retries_at_most_once() -> None:
    client = Mock()
    client.api.containers.return_value = [{"Id": "aa", "State": "exited"}]
    client.api.inspect_container.side_effect = ConnectionResetError()
    manager = RuntimeManager(Settings())
    with patch(CONNECT, return_value=(client, "ssh://one")) as connect:
        with pytest.raises(RuntimeFailure) as failure:
            list_stacks_overview(manager.facade, Settings())
        assert failure.value.error.code == "RUNTIME_UNREACHABLE"
        assert connect.call_count == client.api.containers.call_count == 2
        assert client.api.inspect_container.call_count == client.close.call_count == 2
        manager.close()


def test_shutdown_waits_for_connect_and_actual_client_disposal() -> None:
    client = Mock()
    starting, connected = threading.Event(), threading.Event()
    disposing, disposed = threading.Event(), threading.Event()

    def connect(_: Settings) -> tuple[Mock, str]:
        starting.set()
        assert connected.wait(5)
        return client, "ssh://one"

    def dispose() -> None:
        disposing.set()
        assert disposed.wait(5)

    client.close.side_effect = dispose
    runtime = RuntimeManager(Settings())
    with patch(CONNECT, side_effect=connect), ThreadPoolExecutor(max_workers=2) as pool:
        result = pool.submit(runtime.facade.list_containers_raw)
        try:
            assert starting.wait(3)
            closing = pool.submit(runtime.close)
            with runtime._cond:
                assert runtime._cond.wait_for(lambda: runtime._closed, timeout=3)
            connected.set()
            assert disposing.wait(3)
            with pytest.raises(TimeoutError):
                closing.result(0.1)
        finally:
            connected.set()
            disposed.set()
        closing.result(3)
        with pytest.raises(RuntimeFailure):
            result.result(3)
    client.api.containers.assert_not_called()
    client.close.assert_called_once_with()


@pytest.mark.parametrize("lang,expected", [("en", "log destination"), ("zh", "日志存储位置")])
@pytest.mark.parametrize("status", [500, 501])
async def test_log_driver_errors_are_actionable_and_safe(
    lang: str, expected: str, status: int
) -> None:
    client = Mock()
    client.api.hooks = {"response": []}
    client.api.logs.side_effect = APIError(
        "configured logging driver does not support reading: private-example",
        response=Mock(status_code=status, reason="Unavailable"),
    )
    settings = Settings(language=lang)
    runtime = RuntimeManager(settings)
    with patch(CONNECT, return_value=(client, "ssh://one")) as connect:
        for result in (
            await server._call(
                lambda: diagnose_logs(runtime.facade, settings, "service"), 300, language=lang
            ),
            await server._call(
                lambda: fetch_log_slice(runtime.facade, settings, "service"), 300, language=lang
            ),
        ):
            # A successfully delivered business failure uses the structured envelope.
            assert not result.is_error and result.structured_content["ok"] is False
            assert result.structured_content["data"] is None
            error = result.structured_content["error"]
            assert error["code"] == "INTERNAL_ERROR"
            assert expected in error["remediation"]
            assert "private-example" not in result.model_dump_json()
        assert connect.call_count == 1
        assert client.api.hooks["response"] == []
        client.close.assert_not_called()
        runtime.close()
