import json
from pathlib import Path

import pytest

from docklens_mcp.pipeline.sanitizer import sanitize_env, sanitize_line

FIXTURES = Path(__file__).parent / "fixtures"
MARKERS = (
    "fixture-db-demo-only",
    "FixtureBearerDemo000",
    "Zml4dHVyZUJhc2lj",
    "eyJmaXh0dXJl.eyJwYXlsb2Fk.Zml4dHVyZVNpZw",
    "sk-fixture0000000000000000",
    "ghp_fixture0000000000000000000",
    "AKIA0000FIXTURE00000",
    "xoxb-demo-000000000000",
    "fixture-composite secret",
    "fixture-kv-demo-only",
    "fixture-extra-demo-only",
)


def test_all_fixture_secrets_are_present_in_input_and_absent_from_output() -> None:
    raw = (FIXTURES / "secrets_and_tokens.log").read_text(encoding="utf-8")
    cleaned = "\n".join(sanitize_line(line, ("my_corp_key",)) for line in raw.split("\n"))
    assert all(marker in raw for marker in MARKERS)
    assert sum(cleaned.count(marker) for marker in MARKERS) == 0
    assert "postgres://worker:[REDACTED]@db:5432/app" in cleaned
    assert "Authorization: Bearer [REDACTED]" in cleaned
    assert "authorization=Basic [REDACTED]" in cleaned
    assert cleaned.count("[REDACTED_KEY]") == 4
    assert "[REDACTED_JWT]" in cleaned
    assert '"client_secret":"[REDACTED]","enabled":true' in cleaned
    assert "PORT=8000" in cleaned


def test_terminal_sequences_and_progress_history() -> None:
    raw = (FIXTURES / "ansi_progress_build.log").read_bytes().decode("utf-8")
    assert [sanitize_line(line) for line in raw.split("\n")] == [
        "INFO assembling image",
        "layer verified",
        "WARN build cache unavailable",
        "build help",
        "",
    ]
    assert sanitize_line("\r\r") == ""
    assert sanitize_line("text\x1b]unterminated") == "text"


@pytest.mark.parametrize(
    "key",
    (
        "sEcReT",
        "db_PASSWORD",
        "PassWd",
        "APP_PWD",
        "tokEN",
        "backup_api_KEY",
        "apiKey",
        "access_KEY_id",
        "private_key_PEM",
        "client_Secret_2",
        "credential",
        "http_auth",
        "dsn",
        "cookie_domain",
        "http_session_id",
        "APP_signing_KEY",
    ),
)
def test_sensitive_env_values(key: str) -> None:
    assert sanitize_env(key, "example").model_dump() == {
        "key": key,
        "value": "[REDACTED]",
        "redacted": True,
    }
    assert sanitize_env(key, "").model_dump() == {"key": key, "value": "", "redacted": False}


def test_extra_keys_are_literal_substrings_and_normal_values_are_capped() -> None:
    extra = ("PRIVATE.[salt]?+", "")
    assert sanitize_env("X_PRIVATE.[salt]?+_2", "secret", extra).redacted
    assert not sanitize_env("PRIVATE.xs", "ok", extra).redacted
    assert sanitize_line("X_PRIVATE.[salt]?+_2='secret' other=ok", extra) == (
        "X_PRIVATE.[salt]?+_2='[REDACTED]' other=ok"
    )
    safe = sanitize_env("CONFIG", "a" * 121)
    assert safe.value == "a" * 120 and not safe.redacted
    uri = sanitize_env("DATABASE_URL", "redis://:fake@cache/1")
    assert uri.value == "redis://:[REDACTED]@cache/1" and uri.redacted
    assert not sanitize_env("MODE", "\x1b[31mprod\x1b[0m").redacted


def test_cut_after_redaction_without_partial_credentials() -> None:
    assert sanitize_line("x" * 1000) == "x" * 1000
    assert sanitize_line("a" * 400 + "b" * 451 + "c" * 150) == (
        "a" * 400 + "... [451 chars truncated] ..." + "c" * 150
    )
    assert sanitize_line("TOKEN=" + "x" * 2000) == "TOKEN=[REDACTED]"


def test_nested_json_escaped_values_and_empty_assignments() -> None:
    raw = json.dumps(
        {
            "event": {
                "sEcRet": 'a\\"b,c',
                "safe": 3,
                "credential": 42,
                "API Token": {"user": "x", "key": "y"},
                "PWD": "",
            }
        }
    )
    assert json.loads(sanitize_line(raw)) == {
        "event": {
            "sEcRet": "[REDACTED]",
            "safe": 3,
            "credential": "[REDACTED]",
            "API Token": "[REDACTED]",
            "PWD": "",
        },
    }
    assert sanitize_line('{"secret": {"broken":') == '{"secret": "[REDACTED]"'
    assert sanitize_line("PASSWORD=,PORT=80") == "PASSWORD=,PORT=80"
    assert sanitize_line("PASSWORD='two words") == "PASSWORD='[REDACTED]'"


def test_adjacent_query_parameters_headers_and_empty_json_keys() -> None:
    assert sanitize_line("GET /route?password=visible&auth=second&mode=ok") == (
        "GET /route?password=[REDACTED]&auth=[REDACTED]&mode=ok"
    )
    assert json.loads(
        sanitize_line('{"":"","authorization":"Bearer synthetic word","safe":2}')
    ) == {"": "", "authorization": "[REDACTED]", "safe": 2}
