"""Static application messages selected by the server's configured language."""

import json
import re
from functools import lru_cache
from importlib.resources import files

LANGUAGES = (
    "ar",
    "bg",
    "bn",
    "ca",
    "cs",
    "da",
    "de",
    "el",
    "en",
    "es",
    "et",
    "fi",
    "fr",
    "ga",
    "gsw",
    "hak-Hant",
    "he",
    "hi",
    "hr",
    "id",
    "is",
    "it",
    "ja",
    "ko",
    "lb",
    "lt",
    "lv",
    "mi",
    "ms",
    "mt",
    "nan-Hant",
    "nb",
    "nl",
    "nn",
    "pt",
    "sk",
    "sl",
    "sv",
    "ta",
    "tr",
    "ur",
    "yue-Hant",
    "zh",
    "zh-Hant",
)

_TAG = re.compile(r"([a-z]{2,3})(?:-([a-z]{4}))?(?:-([a-z]{2}|[0-9]{3}))?(?:-[a-z0-9]{1,8})*")
# Canonical equivalents of legacy primary tags or extlang prefixes in this catalog.
_ALIASES = {
    "in": "id",
    "iw": "he",
    "no-bok": "nb",
    "no-nyn": "nn",
    "no-no-ny": "nn",
    "zh-cmn": "cmn",
    "zh-hak": "hak",
    "zh-hakka": "hak",
    "zh-min-nan": "nan",
    "zh-nan": "nan",
    "zh-yue": "yue",
}
_TRADITIONAL = {"yue": "yue-Hant", "hak": "hak-Hant", "nan": "nan-Hant"}


def normalize_language(tag: str) -> str:
    value = tag.strip().replace("_", "-").lower()
    for alias, canonical in _ALIASES.items():
        if value == alias or value.startswith(alias + "-"):
            value = canonical + value[len(alias) :]
            break
    match = _TAG.fullmatch(value)
    if match is None:
        raise ValueError("Unsupported diagnostic language")
    primary, script, region = match.groups()
    if primary in {"cmn", "zh"}:
        if script == "hant" or (script is None and region in {"tw", "hk", "mo"}):
            return "zh-Hant"
        if script in {None, "hans"}:
            return "zh"
    elif primary in _TRADITIONAL:
        if script in {None, "hant"}:
            return _TRADITIONAL[primary]
    elif primary == "no":
        return "nb"
    elif primary in LANGUAGES:
        return primary
    raise ValueError("Unsupported diagnostic language")


@lru_cache(maxsize=len(LANGUAGES))
def _catalog(language: str) -> dict[str, str]:
    resource = files("docklens_mcp").joinpath("locales", f"{normalize_language(language)}.json")
    messages: dict[str, str] = json.loads(resource.read_text(encoding="utf-8"))
    return messages


def translate(language: str, english: str, **values: str | int) -> str:
    template = english if language == "en" else _catalog(language)[english]
    return template.format_map(values) if values else template
