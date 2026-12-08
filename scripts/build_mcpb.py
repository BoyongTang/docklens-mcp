"""Build the cross-platform uv MCP bundle from the release source tree."""

import argparse
import json
import tomllib
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]


def build(output: Path) -> Path:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    manifest = ROOT / "packaging" / "mcpb" / "manifest.json"
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    if (metadata["name"], metadata["version"]) != (project["name"], project["version"]):
        raise ValueError("Bundle name or version differs from pyproject.toml")
    paths = [ROOT / name for name in ("pyproject.toml", "uv.lock", "README.md", "LICENSE")]
    source = ROOT / "src" / "docklens_mcp"
    paths.extend(source.rglob("*.py"))
    paths.extend((source / "locales").glob("*.json"))
    paths.append(source / "py.typed")
    entries = {p.relative_to(ROOT).as_posix(): p for p in paths}
    entries["manifest.json"] = manifest
    output.mkdir(parents=True, exist_ok=True)
    bundle = output / f"{project['name']}-{project['version']}.mcpb"
    # Fixed ZIP metadata and LF line endings keep the registry digest portable.
    with ZipFile(bundle, "w", compression=ZIP_STORED) as archive:
        for name, path in sorted(entries.items()):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, path.read_text(encoding="utf-8").encode("utf-8"))
    return bundle


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    build(parser.parse_args().output_dir)
