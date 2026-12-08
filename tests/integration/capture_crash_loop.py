"""Capture a checked MCP response from the disposable crash-loop example in CI."""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, TextContent


async def capture(wheel: Path, destination: Path) -> None:
    with tempfile.TemporaryDirectory() as directory:
        params = StdioServerParameters(
            command="uvx",
            args=["--isolated", "--from", str(wheel.resolve()), "docklens-mcp"],
            env={"DOCKLENS_LANGUAGE": "en", "DOCKLENS_DOCKER_HOST": "unix:///var/run/docker.sock"},
            cwd=directory,
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("diagnose_logs", {"container": "docklens-docs-crash"})
            assert isinstance(result, CallToolResult) and not result.is_error
            assert len(result.content) == 1 and isinstance(result.content[0], TextContent)
            wire = result.content[0].text
            envelope = json.loads(wire)
            assert envelope == result.structured_content and envelope["ok"]
            assert "docs-demo-only" not in wire
            data = envelope["data"]
            assert data["scanned_lines"] == 3 and data["level_counts"]["error"] == 3
            (group,) = data["clusters"]
            assert group["count"] == 3 and "token=[REDACTED]" in group["sample"]
            assert envelope["meta"]["estimated_tokens"] <= envelope["meta"]["token_budget"]
            destination.write_text(wire + "\n", encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(capture(Path(sys.argv[1]), Path(sys.argv[2])))
