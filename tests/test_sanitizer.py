import json
from pathlib import Path

import pytest

from docklens_mcp.pipeline.sanitizer import sanitize_env, sanitize_line, sanitize_log_lines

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
        "X-API-Key",
        "access-key",
        "private-key",
        "session-id",
        "signing-key",
        "accessKey",
        "privateKey",
        "sessionId",
        "signingKey",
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


@pytest.mark.parametrize(
    "token",
    [
        "ASIA" + "1234DEMO5678TEST",
        "github_pat_" + "A" * 22 + "_" + "B" * 59,
        "AIza" + "Ab9_-" * 7,
        "sk_live_" + "51AbCdEfGhIjKlMnOpQrSt",
        "rk_test_" + "51AbCdEfGhIjKlMnOpQrSt",
        "whsec_" + "AbCdEfGhIjKlMnOpQrStUv",
        "glpat-" + "AbCdEfGhIjKlMnOpQrSt12",
        "hf_" + "AbCdEfGhIjKlMnOpQrStUvWx",
        "npm_" + "AbCdEfGhIjKlMnOpQrStUvWx",
        "pypi-" + "AbCdEfGhIjKlMnOpQrStUvWx",
        "xapp-1-" + "A0123456789-9876543210",
    ],
)
def test_prefixed_provider_credentials_without_a_sensitive_assignment(token: str) -> None:
    assert sanitize_line(f"client received ({token}), ignored") == (
        "client received ([REDACTED_KEY]), ignored"
    )
    env = sanitize_env("CONFIG", f"connection={token}")
    assert env.redacted and env.value == "connection=[REDACTED_KEY]"


@pytest.mark.parametrize(
    "kind",
    [
        "PRIVATE KEY",
        "RSA PRIVATE KEY",
        "ENCRYPTED PRIVATE KEY",
        "OPENSSH PRIVATE KEY",
        "EC PRIVATE KEY",
        "PGP PRIVATE KEY BLOCK",
    ],
)
def test_private_key_in_environment_and_single_log_record(kind: str) -> None:
    begin, end = f"-----BEGIN {kind}-----", f"-----END {kind}-----"
    assert sanitize_line(f"loading {begin}SynthMaterial{end} complete") == (
        "loading [REDACTED_PRIVATE_KEY] complete"
    )
    for separator in ("\n", r"\n"):
        env = sanitize_env("CONFIG", separator.join([begin, "SynthMaterial", end]))
        assert env.redacted and env.value == "[REDACTED]"


def test_private_key_clipped_edges_and_public_certificate() -> None:
    start = "-----BEGIN RSA PRIVATE KEY-----"
    end = "-----END RSA PRIVATE KEY-----"
    body = "StuVwXyZ" * 8
    tail = "YWJjZA=="
    assert sanitize_env("CONFIG", body + "\n" + tail).value == "[REDACTED]"
    assert not sanitize_env("CONFIG", "job running\nstate ready").redacted
    mask = "[REDACTED_PRIVATE_KEY]"
    prefix = "2026-12-08T10:00:00.123456789Z "

    def clean(lines: list[str]) -> list[str]:
        return sanitize_log_lines([prefix + row for row in lines])

    for partial in ([start, body], [body, tail, end], [body, tail], [tail, end]):
        assert clean(partial) == [prefix + mask] * len(partial)
    assert clean([body, tail, "ready now"]) == [prefix + mask, prefix + mask, prefix + "ready now"]
    assert clean(["INFO " + body, "INFO " + tail, "INFO ready"]) == [
        prefix + mask,
        prefix + mask,
        prefix + "INFO ready",
    ]
    assert clean(["INFO boot", "abcd", end + " done"]) == [
        prefix + "INFO boot",
        prefix + mask,
        prefix + mask + " done",
    ]
    assert (
        clean([start, "Proc-Type: 4,ENCRYPTED", "DEK-Info: demo", "", "payload", end])
        == [prefix + mask] * 6
    )
    cert = ["-----BEGIN CERTIFICATE-----", body, "-----END CERTIFICATE-----"]
    assert clean(cert) == [prefix + text for text in cert]
    assert sanitize_line("label PRIVATE KEY NAME") == "label PRIVATE KEY NAME"
    # Prefixed clipped PEM with an unpadded short final line before END.
    assert clean(["INFO " + body, "INFO abcd", "INFO " + end]) == [prefix + mask] * 3
    # Benign first lines ending in '=' or 64-char hex digests must not be wiped as PEM.
    assert clean(["INFO user="]) == [prefix + "INFO user="]
    assert clean(["key="]) == [prefix + "key="]
    sha256 = "a1b2c3d4" * 8
    assert clean(["INFO " + sha256]) == [prefix + "INFO " + sha256]
    assert not sanitize_env("IMAGE_DIGESTS", sha256 + "\n" + sha256).redacted


def test_hyphenated_camelcase_and_multi_cookie_headers() -> None:
    assert sanitize_line("X-API-Key: secret-header-123 status=200") == (
        "X-API-Key: [REDACTED] status=200"
    )
    assert sanitize_line("--api-key=cli-secret --private-key=pem-secret --port=8080") == (
        "--api-key=[REDACTED] --private-key=[REDACTED] --port=8080"
    )
    raw_json = '{"accessKey":"ak-1","privateKey":"pk-2","sessionId":"sid-3","ends-now":"safe"}'
    assert json.loads(sanitize_line(raw_json)) == {
        "accessKey": "[REDACTED]",
        "privateKey": "[REDACTED]",
        "sessionId": "[REDACTED]",
        "ends-now": "safe",
    }
    assert sanitize_line("DEBUG Cookie: pref=dark; flag; sid=SUPER_SECRET status=200") == (
        "DEBUG Cookie: [REDACTED] status=200"
    )
    assert sanitize_line("INFO {Set-Cookie: sid=SECRET_COOKIE; Path=/; HttpOnly, Host: api}") == (
        "INFO {Set-Cookie: [REDACTED], Host: api}"
    )


@pytest.mark.parametrize(
    "header",
    [
        'Cookie: token="fixture-value"',
        "Cookie: token=left}fixture-value",
        'Cookie: a=b; token="fixture-value"; theme=blue',
        "Cookie: a=b; sid='fixture-value'; flag",
        r'Cookie: id="left\"; fixture-value, right"; session=other',
        'Set-Cookie: id="fixture-value"; Path=/; HttpOnly',
        'Set-Cookie: sid=first; Path=/, id="fixture-value"; Secure',
        'Set-Cookie: id=first; Expires=Wed, 09 Jun 2027 10:18:14 GMT; Path=/, sid="fixture-value"',
        "Set-Cookie: id=first; expires=Wednesday, 09-Jun-27 10:18:14 GMT, next=fixture-value",
        "Set-Cookie: id=first; Expires=0, next=fixture-value",
        'cOoKiE: [REDACTED]; name = "fixture-value"; sid=other',
    ],
)
def test_mask_whole_cookie_without_losing_log_context(header: str) -> None:
    expected = header.split(":")[0] + ": [REDACTED] status=403"
    assert sanitize_line(header + " status=403") == expected
    assert sanitize_line(expected) == expected
    assert sanitize_env("LOG", header + " status=403").value == expected


def test_cookie_quotes_in_json_and_clipped_headers() -> None:
    dated = json.dumps(
        {"msg": 'Set-Cookie: sid=x; Expires=Tue, 12 Jan 2027 10:00:00 GMT, theme="fixture-value"'}
    )
    assert json.loads(sanitize_line(dated)) == {"msg": "Set-Cookie: [REDACTED]"}
    nested = json.dumps({"msg": r'Cookie: sid="left\"fixture-value; right"; flag status=403'})
    assert json.loads(sanitize_line(nested)) == {"msg": "Cookie: [REDACTED] status=403"}
    raw = json.dumps({"msg": 'Cookie: foo=bar; sid="fixture-value"', "status": 403})
    assert json.loads(sanitize_line(raw)) == {"msg": "Cookie: [REDACTED]", "status": 403}
    assert sanitize_line('Cookie: a=b; id="fixture-value; more') == "Cookie: [REDACTED]"
    assert sanitize_line("Cookie: a=b; id=; flag; next=test") == "Cookie: [REDACTED]"
    assert sanitize_line("Cookie:") == "Cookie:"
