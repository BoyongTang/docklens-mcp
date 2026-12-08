"""Validate tagged release artifacts before uploading them to GitHub."""

import argparse
import hashlib
import json
import tarfile
import tomllib
from email.parser import BytesHeaderParser
from pathlib import Path
from zipfile import ZipFile


def check_metadata(data: bytes, name: str, version: str) -> None:
    headers = BytesHeaderParser().parsebytes(data)
    if (headers["Name"], headers["Version"]) != (name, version):
        raise ValueError("Distribution metadata does not match the tagged project")


def check_release(tag: str, directory: Path) -> None:
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    name, version = project["name"], project["version"]
    if tag != f"v{version}":
        raise ValueError("Tag does not match the project version")
    stem = f"{name.replace('-', '_')}-{version}"
    wheel = directory / f"{stem}-py3-none-any.whl"
    sdist = directory / f"{stem}.tar.gz"
    bundle = directory / f"{name}-{version}.mcpb"
    if set(directory.iterdir()) - {wheel, sdist, bundle, directory / ".gitignore"}:
        raise ValueError("Unexpected artifact in release directory")
    with ZipFile(wheel) as archive:
        check_metadata(archive.read(f"{stem}.dist-info/METADATA"), name, version)
    with tarfile.open(sdist) as source:
        metadata = source.extractfile(f"{stem}/PKG-INFO")
        if metadata is None:
            raise ValueError("Source distribution has no PKG-INFO")
        with metadata:
            check_metadata(metadata.read(), name, version)
    with ZipFile(bundle) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if (manifest["name"], manifest["version"]) != (name, version):
            raise ValueError("MCPB metadata differs from the tagged project")
    registry = json.loads(Path("server.json").read_text(encoding="utf-8"))
    (package,) = registry["packages"]
    url = f"{project['urls']['Repository']}/releases/download/{tag}/{bundle.name}"
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    if registry["version"] != version or package != {
        "identifier": url,
        "registryType": "mcpb",
        "fileSha256": digest,
        "transport": {"type": "stdio"},
    }:
        raise ValueError("Registry manifest differs from the release bundle")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    args = parser.parse_args()
    check_release(args.tag, args.dist)
