"""Static application messages selected by the server's configured language."""

import json
from functools import lru_cache
from importlib.resources import files

LANGUAGES = ("en", "zh", "hi", "es", "ar", "fr", "bn", "pt", "id", "ur")


def normalize_language(tag: str) -> str:
    primary = tag.strip().replace("_", "-").lower().split("-", 1)[0]
    if primary not in LANGUAGES:
        raise ValueError("Unsupported diagnostic language")
    return primary


@lru_cache(maxsize=len(LANGUAGES))
def _catalog(language: str) -> dict[str, str]:
    resource = files("docklens_mcp").joinpath("locales", f"{normalize_language(language)}.json")
    messages: dict[str, str] = json.loads(resource.read_text(encoding="utf-8"))
    return messages


def translate(language: str, english: str, **values: str | int) -> str:
    template = english if language == "en" else _catalog(language)[english]
    return template.format_map(values) if values else template
