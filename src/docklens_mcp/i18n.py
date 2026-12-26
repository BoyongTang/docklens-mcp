"""Static application messages selected by the server's configured language."""

import json
import re
from functools import lru_cache
from importlib.resources import files

LANGUAGES = ("en", "zh")

_TAG = re.compile(r"([a-z]{2,3})(?:-([a-z]{4}))?(?:-([a-z]{2}|[0-9]{3}))?(?:-[a-z0-9]{1,8})*")
_ALIASES = {
    "zh-cmn": "cmn",
}


def normalize_language(tag: str) -> str:
    value = tag.strip().replace("_", "-").lower()
    for alias, canonical in _ALIASES.items():
        if value == alias or value.startswith(alias + "-"):
            value = canonical + value[len(alias) :]
            break
    match = _TAG.fullmatch(value)
    if match is None:
        raise ValueError("Unsupported diagnostic language")
    primary, script, _region = match.groups()
    if primary == "en" and script in {None, "latn"}:
        return "en"
    if primary in {"cmn", "zh"} and script in {None, "hans", "hant"}:
        return "zh"
    raise ValueError("Unsupported diagnostic language")


@lru_cache(maxsize=len(LANGUAGES))
def _catalog(language: str) -> dict[str, str]:
    resource = files("docklens_mcp").joinpath("locales", f"{normalize_language(language)}.json")
    messages: dict[str, str] = json.loads(resource.read_text(encoding="utf-8"))
    return messages


def translate(language: str, english: str, **values: str | int) -> str:
    template = english if language == "en" else _catalog(language)[english]
    return template.format_map(values) if values else template
