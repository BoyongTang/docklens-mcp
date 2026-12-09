# Install Docklens MCP in Cline

With Cline CLI, uv and Python 3.11 or later available, run this command in the Cline profile that will use the server:

```sh
cline mcp add docklens --transport stdio --yes -- uvx docklens-mcp
```

Reopen Cline and check the tools registered under `docklens`: `list_stacks_overview`, `inspect_container_fault`, `diagnose_logs`, `fetch_log_slice`, and `analyze_network_ports`. Docker can be offline for tool discovery. Diagnosing containers requires read access to the Docker Engine.

For clients configured with JSON, use the [README quick start](https://github.com/BoyongTang/docklens-mcp#quick-start).
