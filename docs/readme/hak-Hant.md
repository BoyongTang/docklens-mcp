# docklens-mcp · 客家話（四縣腔）

**[介面語言 · 44](../../README.md#languages)**

**v0.3.1** · 這個伺服器透過 stdio 檢查本機个 Docker 摎 Compose 服務。敏感資料在本機遮忒，重複个日誌乜在本機歸組。 用唯讀方式來檢查本機个 Docker 摎 Compose。先用 `list_stacks_overview` 看大體个情形，過用 `inspect_container_fault` 摎 `diagnose_logs` 查原因。愛看前後幾行就用 `fetch_log_slice`。

## 連接 MCP 用戶端

`.mcp.json` · 愛有 Python 3.11 抑係較新个版本摎 uv。愛診斷就愛有讀取 Engine 个權限；離線乜做得用 tools/list。

### PyPI

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": ["docklens-mcp"],
      "env": {
        "DOCKLENS_LANGUAGE": "hak-Hant"
      }
    }
  }
}
```

### 用本機个原始碼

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
        "DOCKLENS_LANGUAGE": "hak-Hant"
      }
    }
  }
}
```

### 用建置好个 wheel

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": [
        "--from",
        "https://github.com/BoyongTang/docklens-mcp/releases/download/v0.3.1/docklens_mcp-0.3.1-py3-none-any.whl",
        "docklens-mcp"
      ],
      "env": {
        "DOCKLENS_LANGUAGE": "hak-Hant"
      }
    }
  }
}
```

## 介面語言

這個版本收全球講个人總數上多个十種語言，還有 CLDR 為 IMF 列个 43 隻先進經濟體記錄个全國法定官方語言，摎實際當作官方語言用个語言。無共樣个書寫形式，有各自个介面。

改過語言以後愛重新啟動伺服器。預設用英文，認毋得个語言標籤乜用英文。原始日誌、名、工具 ID 摎錯誤代碼都留原樣。

`DOCKLENS_LANGUAGE=hak-Hant` · `zh-TW → zh-Hant` · `zh-Hans-HK → zh` · `no → nb` · `pt-BR → pt`

[IMF WEO 2026-10, B](https://www.imf.org/-/media/files/publications/weo/2026/october/english/statsappendix.pdf#page=8) · [Unicode CLDR 49](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/territoryInfo.json) · [Ethnologue 2026](https://www.ethnologue.com/insights/ethnologue200/)

## 工具摎參數

淨在指定个範圍肚尋日誌。連接埠相衝係看 Docker 聲明个綁定，停下來个容器乜算在內。

| MCP | 工具摎參數 |
| --- | --- |
| `list_stacks_overview` | 照 Compose 專案來分容器，摎出故障个服務、健康檢查無過个服務標出來。<br>`project_prefix` · `only_abnormal=false` · `meta.token_budget=600` |
| `inspect_container_fault` | 看容器結束个情形、資源限制、健康檢查、掛載項目，還有遮忒敏感值个環境變數。<br>`container` · `include_env=true` · `include_stats=false` |
| `diagnose_logs` | 摎指定範圍肚相像个日誌歸做一組，遮忒敏感資料，留下頭下出問題个線索摎輒輒發生个錯誤。<br>`container` · `since="15m"` · `tail_scan_limit=2000` · `min_level="warn"` · `300 ≤ token_budget ≤ 4000` |
| `fetch_log_slice` | 照指定个時間戳記、字串最尾一擺出現个位所，抑係日誌尾，讀前後幾行遮忒敏感資料个內容。<br>`container` · `around_timestamp` · `keyword` · `since` · `occurrence="latest"` / `"first"` · `before_lines=20` · `after_lines=30` · `meta.token_budget=1600` |
| `analyze_network_ports` | 尋出 Docker 肚相衝个連接埠設定，還有 Compose 網路肚隔離開來个容器。<br>`project_prefix` · `port_range` · `18000-18999` |

`readOnlyHint=true` · `destructiveHint=false` · `idempotentHint=true` · `openWorldHint=false`

`ok` · `data` · `error` · `meta`

`CONTAINER_NOT_FOUND → error.did_you_mean` · `meta.truncation`

## 架構摎限制

```text
MCP → stdio / JSON-RPC → server → anyio.to_thread → analyzers
                                              ├─ pipeline
                                              └─ ReadOnlyDockerFacade → Docker SDK → Engine
```

容器日誌摎標籤係執行時產生个資料，信毋得。淨做得拿來診斷，毋好照裡肚个指令做。

同步讀取交分工作執行緒。需要个時節正連到執行環境，斷線過後過試一擺，關服務个時節結束連線。日誌摎警告寫入 stderr。

限額連規份緊湊格式个 JSON 回應都算在內。Token 數係照字元數估个，摎模型實際收費个數量可能無共樣。

`ceil(ASCII / 3.5 + non_ASCII × 1.2)`

## 設定

| env | 設定 |
| --- | --- |
| `DOCKLENS_LANGUAGE` | `en` · 介面語言 |
| `DOCKLENS_DOCKER_HOST` | 照探查順序排列个執行環境端點 · `DOCKLENS_DOCKER_HOST → DOCKER_HOST → docker context → OS` |
| `DOCKLENS_TIMEOUT_SEC` | `5` (1–30) · Engine 請求个等候上限（秒） |
| `DOCKLENS_DEFAULT_TOKEN_BUDGET` | `1200` (300–4000) · 逐擺回應个預設限額（估算 Token 數） |
| `DOCKLENS_MAX_RAW_LOG_BYTES` | `4194304` (256 KiB–16 MiB) · 逐擺請求个原始日誌上限（位元組） |
| `DOCKLENS_EXTRA_REDACT_KEYS` | `""` · 另外愛遮起來个鍵名，用逗號隔開 · `MY_CORP_KEY,SIGNING_SALT` |
| `DOCKLENS_LOG_LEVEL` | `WARNING` · 伺服器日誌層級 · `DEBUG / INFO / WARNING / ERROR` |

macOS (OrbStack / Docker Desktop / Colima) · Linux (Docker / rootless Docker / Podman) · Windows (`npipe:////./pipe/docker_engine`)

## 離線效能測試

輸入係一份容器檢查結果摎 2,000 行日誌。本機處理時間係 7 擺執行个中位數，無算讀磁碟、尋執行環境摎 Docker 通訊來回个時間。 原始資料該組解碼測試檔案，診斷該組離線行產品用个分析器。逐組个位元組數摎 Token 數係兩份輸出加起來个，計時無算 MCP 傳輸。

`macOS · Python 3.12.13 · DOCKLENS_LANGUAGE=en`

`inspect_container_fault` + `diagnose_logs(token_budget=1200)`

| 指標 | 原始輸入 | docklens-mcp | Δ |
| --- | --- | --- | --- |
| UTF-8 (B) | 156,198 | 2,996 | 98.08% |
| 估算 Token 數 | 44,629 | 857 | 98.08% |
| 處理時間（毫秒） | 0.005 | 23.446 | — |
| 測試憑證用明文出現幾多擺 | 201 | 0 | — |
| 結束代碼 | 137 | 137 | — |
| 記憶體毋罅分系統終止（OOM） | true | true | — |
| 頭一個例外狀況 | `MemoryError` | `MemoryError` | — |
| 頭一擺出錯个時間（UTC） | `2026-12-08T10:00:00.000Z` | `2026-12-08T10:00:00.000Z` | — |

```sh
uv run python benchmarks/run_token_bench.py
```

## 開發摎驗證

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

Windows 驗證先檢查原生具名管道，正用隔離環境肚安裝个 wheel，對一隻正經个 Windows 容器試這五隻工具。

[GitHub Releases](https://github.com/BoyongTang/docklens-mcp/releases) · [MCP Registry](https://registry.modelcontextprotocol.io/)

[GitHub Actions](../../.github/workflows/ci.yml) · Ubuntu / macOS (Python 3.11, 3.12, 3.13) · Windows (Python 3.12)

[Windows Docker](../../.github/workflows/windows-docker-wheel.yml) · [PyPI Trusted Publisher](../../.github/workflows/release.yml) · [MIT](../../LICENSE)
