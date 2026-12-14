import importlib.util
import json
from importlib.resources import files
from pathlib import Path
from types import ModuleType

import pytest

from docklens_mcp import __version__, server

SMOKE = Path(__file__).parent / "integration" / "windows_wheel_smoke.py"


def load_smoke() -> ModuleType:
    spec = importlib.util.spec_from_file_location("windows_wheel_smoke", SMOKE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def english_catalog() -> dict[str, str]:
    path = files("docklens_mcp").joinpath("locales", "en.json")
    catalog: dict[str, str] = json.loads(path.read_text(encoding="utf-8"))
    return catalog


async def test_smoke_expectations_match_registered_descriptions() -> None:
    smoke = load_smoke()
    catalog = english_catalog()
    for tool in await server.mcp.list_tools():
        paragraphs = smoke.expected_paragraphs(tool.name, __version__, catalog)
        assert tool.description == " ".join(paragraphs)
        assert paragraphs == smoke.expected_paragraphs(tool.name, "0.3.2", catalog)


@pytest.mark.parametrize("tool", ["list_stacks_overview", "fetch_log_slice"])
def test_smoke_still_replays_the_published_031_wheel(tool: str) -> None:
    smoke = load_smoke()
    published = {
        text: text
        for name in smoke.DISPLAY
        for text in (smoke.DISPLAY[name][1], smoke.DISPLAY_DETAIL_V031[name])
    }
    expected = [smoke.DISPLAY_DETAIL_V031[tool]]
    if tool != "fetch_log_slice":
        expected.insert(0, smoke.DISPLAY[tool][1])
    assert smoke.expected_paragraphs(tool, "0.3.1", published) == expected
    assert smoke.expected_paragraphs(tool, "0.1.0", {}) == [smoke.DISPLAY[tool][1]]
    with pytest.raises(smoke.CheckFailed):
        smoke.expected_paragraphs(tool, "0.3.1", {})
