import logging

import pytest
from pydantic import ValidationError

from docklens_mcp.config import Settings
from docklens_mcp.schemas import (
    ErrorPayload,
    ResponseMeta,
    ToolEnvelope,
    TruncationMeta,
)


def test_defaults_and_real_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings.from_env({}).model_dump() == {
        "language": "en",
        "docker_host": None,
        "timeout_sec": 5.0,
        "default_token_budget": 1200,
        "max_raw_log_bytes": 4194304,
        "extra_redact_keys": (),
        "log_level": "WARNING",
    }
    monkeypatch.setenv("DOCKLENS_DEFAULT_TOKEN_BUDGET", "900")
    assert Settings.from_env().default_token_budget == 900


@pytest.mark.parametrize("budget,timeout,cap", [(300, 1, 262144), (4000, 30, 16777216)])
def test_inclusive_bounds_and_extra_keys(budget: int, timeout: int, cap: int) -> None:
    conf = Settings.from_env(
        {
            "DOCKLENS_DEFAULT_TOKEN_BUDGET": str(budget),
            "DOCKLENS_TIMEOUT_SEC": str(timeout),
            "DOCKLENS_MAX_RAW_LOG_BYTES": str(cap),
            "DOCKLENS_EXTRA_REDACT_KEYS": "MY.CORP, [salt], ,MY.CORP",
            "DOCKLENS_LOG_LEVEL": "DEBUG",
        }
    )
    assert (conf.default_token_budget, conf.timeout_sec, conf.max_raw_log_bytes) == (
        budget,
        timeout,
        cap,
    )
    assert conf.extra_redact_keys == ("MY.CORP", "[salt]")
    assert conf.log_level == "DEBUG"


@pytest.mark.parametrize(
    "uri",
    [
        "unix:///var/run/docker.sock",
        "npipe:////./pipe/docker_engine",
        "tcp://127.0.0.1:2375",
        "tcp://[::1]:2375",
        "ssh://user@host",
    ],
)
def test_valid_hosts(uri: str) -> None:
    assert Settings.from_env({"DOCKLENS_DOCKER_HOST": uri}).docker_host == uri


@pytest.mark.parametrize(
    "field,value",
    [
        ("DOCKER_HOST", "file:///etc/passwd"),
        ("DOCKER_HOST", "unix://"),
        ("DOCKER_HOST", "npipe:////./pipe/"),
        ("DOCKER_HOST", "tcp://host:65536"),
        ("DOCKER_HOST", "tcp://host:0"),
        ("DOCKER_HOST", "ssh://user@host:0"),
        ("DOCKER_HOST", "tcp://user:private@host:2375"),
        ("DOCKER_HOST", "unix:///sock?token=private"),
        ("LOG_LEVEL", "TRACE"),
        ("TIMEOUT_SEC", "nan"),
        ("TIMEOUT_SEC", "31"),
        ("DEFAULT_TOKEN_BUDGET", "299"),
        ("DEFAULT_TOKEN_BUDGET", "4001"),
        ("MAX_RAW_LOG_BYTES", "lots"),
        ("MAX_RAW_LOG_BYTES", "16777217"),
    ],
)
def test_invalid_value_has_local_fallback(
    field: str, value: str, caplog: pytest.LogCaptureFixture
) -> None:
    key = "DOCKLENS_" + field
    conf = Settings.from_env({key: value, "DOCKLENS_EXTRA_REDACT_KEYS": "CUSTOM"})
    assert conf == Settings(extra_redact_keys=("CUSTOM",))
    assert [(record.levelno, key in record.getMessage()) for record in caplog.records] == [
        (logging.WARNING, True)
    ]
    assert value not in caplog.text


def test_envelope_defaults_and_validation() -> None:
    error = ErrorPayload(code="INTERNAL_ERROR", message="unexpected", remediation="try again")
    meta = ResponseMeta(estimated_tokens=40)
    envelope = ToolEnvelope[str](ok=False, error=error, meta=meta)
    assert ToolEnvelope[str].model_validate_json(envelope.model_dump_json()) == envelope
    assert error.did_you_mean == [] and error.details == {}
    assert meta.truncation == TruncationMeta() and envelope.data is None
    with pytest.raises(ValidationError):
        ResponseMeta.model_validate({"estimated_tokens": 1, "unknown": 2})
