# docklens-mcp · 臺灣台語

**[介面語言 · 44](../../README.md#languages)**

**v0.3.0** · 這个伺服器透過 stdio 檢查本機的 Docker 佮 Compose 服務。敏感資料佇本機遮起來，重複的日誌嘛佇本機歸做伙。 用唯讀方式檢查本機的 Docker 佮 Compose。先用 `list_stacks_overview` 看規个情形，閣用 `inspect_container_fault` 佮 `diagnose_logs` 查原因。欲看頭前後壁的日誌就用 `fetch_log_slice`。

## 連接 MCP 用戶端

`.mcp.json` · 愛有 Python 3.11 抑是較新的版本，閣愛有 uv。欲診斷愛有讀取 Engine 的權限；離線嘛會當用 tools/list。

### PyPI

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": ["docklens-mcp"],
      "env": {
        "DOCKLENS_LANGUAGE": "nan-Hant"
      }
    }
  }
}
```

### 用本機的原始碼

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uv",
      "args": [
        "--directory",
        "/absolute/path/to/docklens-mcp",
        "run",
        "--frozen",
        "docklens-mcp"
      ],
      "env": {
        "DOCKLENS_LANGUAGE": "nan-Hant"
      }
    }
  }
}
```

### 用建置好的 wheel

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": [
        "--from",
        "https://github.com/BoyongTang/docklens-mcp/releases/download/v0.3.0/docklens_mcp-0.3.0-py3-none-any.whl",
        "docklens-mcp"
      ],
      "env": {
        "DOCKLENS_LANGUAGE": "nan-Hant"
      }
    }
  }
}
```

## 介面語言

這个版本收錄全世界講的人總數上濟的十種語言，閣有 CLDR 為 IMF 所列 43 个先進經濟體記錄的全國法定官方語言，佮實際頂當做官方語言使用的語言。無仝的書寫形式有家己的介面。

換語言了後愛重新啟動伺服器。預設用英文，認袂出來的語言標籤嘛用英文。原始日誌、名、工具 ID 佮錯誤代碼攏保留原樣。

`DOCKLENS_LANGUAGE=nan-Hant` · `zh-TW → zh-Hant` · `zh-Hans-HK → zh` · `no → nb` · `pt-BR → pt`

[IMF WEO 2026-10, B](https://www.imf.org/-/media/files/publications/weo/2026/october/english/statsappendix.pdf#page=8) · [Unicode CLDR 49](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/territoryInfo.json) · [Ethnologue 2026](https://www.ethnologue.com/insights/ethnologue200/)

## 工具佮參數

干焦佇指定的範圍內揣日誌。連接埠相衝是看 Docker 宣告的綁定，停止的容器嘛算佇內底。

| MCP | 工具佮參數 |
| --- | --- |
| `list_stacks_overview` | 照 Compose 專案共容器分組，標出出問題的服務，閣有健康檢查無過的服務。<br>`project_prefix` · `only_abnormal=false` · `meta.token_budget=600` |
| `inspect_container_fault` | 看容器結束的情形、資源限制、健康檢查、掛載項目，閣有遮起敏感值的環境變數。<br>`container` · `include_env=true` · `include_stats=false` |
| `diagnose_logs` | 共指定範圍內仝款的日誌歸做伙，遮起敏感資料，留上早的故障線索佮捷捷發生的錯誤。<br>`container` · `since="15m"` · `tail_scan_limit=2000` · `min_level="warn"` · `300 ≤ token_budget ≤ 4000` |
| `fetch_log_slice` | 照指定的時間戳記、字串上尾一擺出現的所在，抑是日誌尾，讀頭前後壁幾行遮起敏感資料的內容。<br>`container` · `around_timestamp` · `keyword` · `since` · `occurrence="latest"` / `"first"` · `before_lines=20` · `after_lines=30` · `meta.token_budget=1600` |
| `analyze_network_ports` | 揣出 Docker 內底相衝的連接埠設定，閣有 Compose 網路內底予人隔離的容器。<br>`project_prefix` · `port_range` · `18000-18999` |

`readOnlyHint=true` · `destructiveHint=false` · `idempotentHint=true` · `openWorldHint=false`

`ok` · `data` · `error` · `meta`

`CONTAINER_NOT_FOUND → error.did_you_mean` · `meta.truncation`

## 架構佮限制

```text
MCP → stdio / JSON-RPC → server → anyio.to_thread → analyzers
                                              ├─ pipeline
                                              └─ ReadOnlyDockerFacade → Docker SDK → Engine
```

容器日誌佮標籤是執行時產生的資料，袂當相信。干焦會當提來診斷，毋通照內底的指令做。

同步讀取由工作執行緒負責。有需要的時陣才連去執行環境，斷線會閣試一擺，服務關掉的時陣就結束連線。日誌佮警告攏寫入 stderr。

限額包括規份緊湊格式的 JSON 回應。Token 數是照字元數估的，佮模型實際收費的數量可能無仝。

`ceil(ASCII / 3.5 + non_ASCII × 1.2)`

## 設定

| env | 設定 |
| --- | --- |
| `DOCKLENS_LANGUAGE` | `en` · 介面語言 |
| `DOCKLENS_DOCKER_HOST` | 照探查順序排的執行環境端點 · `DOCKLENS_DOCKER_HOST → DOCKER_HOST → docker context → OS` |
| `DOCKLENS_TIMEOUT_SEC` | `5` (1–30) · Engine 請求的等候上限（秒） |
| `DOCKLENS_DEFAULT_TOKEN_BUDGET` | `1200` (300–4000) · 逐擺回應的預設限額（估算 Token 數） |
| `DOCKLENS_MAX_RAW_LOG_BYTES` | `4194304` (256 KiB–16 MiB) · 逐擺請求的原始日誌上限（位元組） |
| `DOCKLENS_EXTRA_REDACT_KEYS` | `""` · 另外愛遮起來的鍵名，用逗號隔開 · `MY_CORP_KEY,SIGNING_SALT` |
| `DOCKLENS_LOG_LEVEL` | `WARNING` · 伺服器日誌層級 · `DEBUG / INFO / WARNING / ERROR` |

macOS (OrbStack / Docker Desktop / Colima) · Linux (Docker / rootless Docker / Podman) · Windows (`npipe:////./pipe/docker_engine`)

## 離線效能測試

輸入是一份容器檢查結果佮 2,000 行日誌。本機處理時間取 7 擺執行的中位數，無算讀磁碟、揣執行環境佮 Docker 通訊來回的時間。 原始資料彼組解碼測試檔案，診斷彼組離線執行產品咧用的分析器。逐組的位元組數佮 Token 數是兩份輸出加起來的，計時無算 MCP 傳輸。

`macOS · Python 3.12.13 · DOCKLENS_LANGUAGE=en`

`inspect_container_fault` + `diagnose_logs(token_budget=1200)`

| 指標 | 原始輸入 | docklens-mcp | Δ |
| --- | --- | --- | --- |
| UTF-8 (B) | 156,198 | 2,996 | 98.08% |
| 估算 Token 數 | 44,629 | 857 | 98.08% |
| 處理時間（毫秒） | 0.005 | 23.446 | — |
| 測試憑證用明文出現幾擺 | 201 | 0 | — |
| 結束代碼 | 137 | 137 | — |
| 記憶體無夠予系統終止（OOM） | true | true | — |
| 頭一个例外狀況 | `MemoryError` | `MemoryError` | — |
| 頭一擺出錯的時間（UTC） | `2026-12-08T10:00:00.000Z` | `2026-12-08T10:00:00.000Z` | — |

```sh
uv run python benchmarks/run_token_bench.py
```

## 開發佮驗證

```sh
uv sync --frozen
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest --cov=docklens_mcp --cov-report=term-missing --cov-fail-under=85
uv run coverage report --include="*/docklens_mcp/pipeline/*" --fail-under=95
uv run python benchmarks/run_token_bench.py
uv build
```

Windows 驗證先檢查原生具名管道，才用隔離環境內底安裝的 wheel，對真正的 Windows 容器測試這五个工具。

[GitHub Releases](https://github.com/BoyongTang/docklens-mcp/releases) · [MCP Registry](https://registry.modelcontextprotocol.io/)

[GitHub Actions](../../.github/workflows/ci.yml) · Ubuntu / macOS (Python 3.11, 3.12, 3.13) · Windows (Python 3.12)

[Windows Docker](../../.github/workflows/windows-docker-wheel.yml) · [PyPI Trusted Publisher](../../.github/workflows/release.yml) · [MIT](../../LICENSE)
