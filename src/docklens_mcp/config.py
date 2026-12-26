"""Validated local settings, with independent fallback for invalid environment values."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from docklens_mcp.i18n import normalize_language

_LOG = logging.getLogger(__name__)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    language: str = "en"
    docker_host: str | None = None
    timeout_sec: float = Field(default=5.0, ge=1.0, le=30.0, allow_inf_nan=False)
    default_token_budget: int = Field(default=1200, ge=300, le=4000)
    max_raw_log_bytes: int = Field(default=4_194_304, ge=262_144, le=16_777_216)
    extra_redact_keys: tuple[str, ...] = ()
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "WARNING"

    @field_validator("language")
    @classmethod
    def _language(cls, value: str) -> str:
        return normalize_language(value)

    @field_validator("docker_host")
    @classmethod
    def _valid_endpoint(cls, value: str | None) -> str | None:
        if value is None:
            return None
        uri = urlsplit(value)
        if any(ch.isspace() or ord(ch) < 32 for ch in value) or uri.query or uri.fragment:
            raise ValueError("invalid Docker endpoint")
        if uri.scheme == "unix" and not uri.netloc and uri.path.startswith("/"):
            return value
        if (
            uri.scheme == "npipe"
            and not uri.netloc
            and uri.path.startswith("//./pipe/")
            and len(uri.path) > len("//./pipe/")
        ):
            return value
        # Reading .port validates the numeric range as well; reject port 0.
        valid_port = (uri.port is not None and uri.port > 0) or (
            uri.port is None and uri.scheme == "ssh"
        )
        if (
            uri.scheme in {"tcp", "ssh"}
            and uri.hostname
            and uri.path in {"", "/"}
            and valid_port
            and uri.password is None
        ):
            return value
        raise ValueError("expected a unix, npipe, tcp, or ssh endpoint")

    @field_validator("extra_redact_keys", mode="before")
    @classmethod
    def _split_keys(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(dict.fromkeys(key for item in value.split(",") if (key := item.strip())))
        return value

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Self:
        source = os.environ if environ is None else environ
        values = {
            field: source[key]
            for field in cls.model_fields
            if (key := f"DOCKLENS_{field.upper()}") in source
        }
        try:
            return cls.model_validate(values)
        except ValidationError as exc:
            for error in exc.errors(include_input=False, include_context=False, include_url=False):
                field = str(error["loc"][0])
                values.pop(field, None)
                _LOG.warning("Invalid DOCKLENS_%s; using its default", field.upper())
            return cls.model_validate(values)
