# docklens-mcp

`docklens-mcp` v0.3.0 是面向 Docker 和 Compose 的本地只读诊断服务。MCP 客户端可以先找到异常容器，再查看退出原因、资源限制或重复出现的错误。日志在本机完成脱敏和聚类，服务通过标准输入输出与客户端通信。

<a id="languages"></a>

## README 语言 · Languages

[简体中文](README.md) · [English](docs/readme/en.md) · [繁體中文](docs/readme/zh-Hant.md) · [العربية](docs/readme/ar.md) · [Български](docs/readme/bg.md) · [বাংলা](docs/readme/bn.md) · [Català](docs/readme/ca.md) · [Čeština](docs/readme/cs.md) · [Dansk](docs/readme/da.md) · [Deutsch](docs/readme/de.md) · [Ελληνικά](docs/readme/el.md) · [Español](docs/readme/es.md) · [Eesti](docs/readme/et.md) · [Suomi](docs/readme/fi.md) · [Français](docs/readme/fr.md) · [Gaeilge](docs/readme/ga.md) · [Schwiizerdütsch](docs/readme/gsw.md) · [客家話（四縣腔）](docs/readme/hak-Hant.md) · [עברית](docs/readme/he.md) · [हिन्दी](docs/readme/hi.md) · [Hrvatski](docs/readme/hr.md) · [Bahasa Indonesia](docs/readme/id.md) · [Íslenska](docs/readme/is.md) · [Italiano](docs/readme/it.md) · [日本語](docs/readme/ja.md) · [한국어](docs/readme/ko.md) · [Lëtzebuergesch](docs/readme/lb.md) · [Lietuvių](docs/readme/lt.md) · [Latviešu](docs/readme/lv.md) · [Te reo Māori](docs/readme/mi.md) · [Bahasa Melayu](docs/readme/ms.md) · [Malti](docs/readme/mt.md) · [臺灣台語](docs/readme/nan-Hant.md) · [Norsk bokmål](docs/readme/nb.md) · [Nederlands](docs/readme/nl.md) · [Norsk nynorsk](docs/readme/nn.md) · [Português](docs/readme/pt.md) · [Slovenčina](docs/readme/sk.md) · [Slovenščina](docs/readme/sl.md) · [Svenska](docs/readme/sv.md) · [தமிழ்](docs/readme/ta.md) · [Türkçe](docs/readme/tr.md) · [اردو](docs/readme/ur.md) · [粵語（繁體）](docs/readme/yue-Hant.md)

## 接入 MCP 客户端

需要 Python 3.11+ 和 uv。诊断现有容器时，当前用户需要有相应 Engine 端点的读取权限。服务在首次查询时连接运行时，因此守护进程关闭时，客户端仍然可以初始化并列出工具。

本地检出可使用以下 `.mcp.json`。将路径替换为项目根目录的绝对路径。

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uv",
      "env": {"DOCKLENS_LANGUAGE": "zh"},
      "args": ["--directory", "/absolute/path/to/docklens-mcp", "run", "--frozen", "docklens-mcp"]
    }
  }
}
```

使用本地构建的 wheel 时，将 `command` 改为 `uvx`，将 `args` 改为 `["--from", "/absolute/path/to/docklens_mcp-0.3.0-py3-none-any.whl", "docklens-mcp"]`。

## 切换诊断语言

在客户端的 `.mcp.json` 中设置 `env.DOCKLENS_LANGUAGE`，然后重启该 MCP 服务。默认英语。未知标签会在 stderr 留下警告并回退到英语。工具标题、说明、业务错误、修复建议、退出原因、日志提示和网络告警随语言切换。原始日志、容器名称、协议标识保留原文，Token 预算按实际输出核算。

| 需要的界面 | 设置示例 |
|---|---|
| 简体中文 / 繁體中文 | `zh` / `zh-Hant`。无显式文字标签时，`zh-TW`、`zh-HK`、`zh-MO` 选繁体；`zh-Hans-HK` 选简体。 |
| 繁體粵語 / 四縣客語 / 臺灣台語 | `yue-Hant` / `hak-Hant` / `nan-Hant`，亦接受 `yue` / `hak` / `nan`。 |
| 挪威语的两种书写标准 | `nb`（Bokmål，亦接受 `no`）/ `nn`（Nynorsk）。 |
| 带地区的其他语言 | `pt-BR` 选葡萄牙语，`de-AT` 选德语。 |

44 个界面版本保留了 Ethnologue 2026 全球总使用人数（含第二语言）前十语言。扩展范围采用 IMF 2026 年 10 月列出的 43 个发达经济体，收录 Unicode CLDR 49 将其列为全国官方或事实官方的语言，合并同一书写界面的重复代码。首页各语言入口均提供完整指南，接入示例自带对应的语言代码。 [IMF WEO 2026-10, B](https://www.imf.org/-/media/files/publications/weo/2026/october/english/statsappendix.pdf#page=8) · [Unicode CLDR 49](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/territoryInfo.json) · [Ethnologue 2026](https://www.ethnologue.com/insights/ethnologue200/)

## 工具速查

| 工具 | 何时使用 | 主要参数与结果 |
|---|---|---|
| `list_stacks_overview` | 查哪些服务需要排障 | `project_prefix` 过滤项目，`only_abnormal` 聚焦异常。返回容器数、异常数及优先保留的容器，预算 600。 |
| `inspect_container_fault` | 解释退出、OOM 或不健康状态 | 必填 `container`。默认返回脱敏环境变量，可设 `include_env=false`。设置 `include_stats=true` 可对运行中的容器取一次资源快照。 |
| `diagnose_logs` | 从重复日志中找首次错误及高频模式 | 必填 `container`。默认查看最近 `15m`、最多 2,000 行，优先返回 warn 及以上事件。`token_budget` 可取 300–4,000。 |
| `fetch_log_slice` | 阅读一条故障记录的上下文 | 必填 `container`。支持 RFC3339 时间锚点、忽略大小写的关键字或尾部模式。默认前 20 行、后 30 行，总预算 1,600。 |
| `analyze_network_ports` | 查端口绑定重叠或项目内的网络隔离 | 可传 `project_prefix` 和 `port_range`（如 `18000-18999`）。视野限于 Docker 声明的绑定，包括已停止容器再次启动时可能遇到的冲突。 |

五个工具均声明只读、非破坏、幂等和封闭世界注解。每次调用返回 `ok`、`data`、`error` 和 `meta`。遇到 `CONTAINER_NOT_FOUND` 可查看 `error.did_you_mean`；遇到裁剪可查看 `meta.truncation`，再缩小时间或项目范围。日志和标签是容器提供的不可信诊断数据。

## 架构

```text
MCP 客户端 ── stdio / JSON-RPC ──► server ── anyio 工作线程 ──► analyzers
                                                               ├──► pipeline
                                                               │    清洗脱敏 → 多行归并 → 模板聚类 → 预算裁剪
                                                               └──► ReadOnlyDockerFacade
                                                                    └──► Docker SDK → Engine
共享契约：Settings、Pydantic 输出模型与 ToolEnvelope
```

运行时按 `DOCKLENS_DOCKER_HOST`、`DOCKER_HOST`、活跃 Docker context、平台默认端点的顺序发现服务。macOS 可发现 OrbStack、Docker Desktop 和 Colima，Linux 可发现标准 Engine 和 rootless Docker/Podman，Windows 使用 Named Pipe。SDK 连接由 lifespan 持有，连接丢失后最多重连一次。诊断日志和 Python 警告写入 stderr。

Token 预算作用于单份完整、紧凑序列化的工具响应，包含元数据和截断标记。项目按 `ceil(ASCII 字符数 / 3.5 + 非 ASCII 字符数 × 1.2)` 估算。客户端可以从 MCP 的文本或结构化字段中读取同一份响应。模型分词器、协议帧和客户端自行附加的上下文会影响实际计费 Token 数。

## 配置

| 环境变量 | 默认值 | 用途 |
|---|---|---|
| `DOCKLENS_LANGUAGE` | `en` | 服务端工具说明与诊断消息语言 |
| `DOCKLENS_DOCKER_HOST` | 自动发现 | 优先尝试指定的 Unix socket、Named Pipe、TCP 或 SSH 端点 |
| `DOCKLENS_TIMEOUT_SEC` | `5` | 单次 Engine 请求超时，1–30 秒 |
| `DOCKLENS_DEFAULT_TOKEN_BUDGET` | `1200` | 默认诊断预算，300–4,000 |
| `DOCKLENS_MAX_RAW_LOG_BYTES` | `4194304` | 单次原始日志尾窗，256 KiB–16 MiB |
| `DOCKLENS_EXTRA_REDACT_KEYS` | 空 | 逗号分隔的敏感键名字面子串，例如 `MY_CORP_KEY,SIGNING_SALT` |
| `DOCKLENS_LOG_LEVEL` | `WARNING` | `DEBUG`、`INFO`、`WARNING` 或 `ERROR` |

## 离线基准

在 macOS、Python 3.12.13 上运行 `uv run python benchmarks/run_token_bench.py` 得到下表。输入为完整的 OOM 容器 inspect JSON 和带时间戳的 2,000 行崩溃循环日志。对照组按原样解码两份文件，诊断组经离线门面调用实际的 `inspect_container_fault` 与 `diagnose_logs(token_budget=1200)`。字节数和估算 Token 数分别按两份输出求和。耗时取预热后 7 次本地处理的中位数，范围包括生成输出，排除文件读取、Docker RPC 和 MCP 通信。

| 指标 | 原始输入 | docklens-mcp | 降幅 |
| --- | --- | --- | --- |
| UTF-8 字节数 | 156,198 | 2,996 | 98.08% |
| 估算 Token 数 | 44,629 | 857 | 98.08% |
| 本地处理耗时（7 次中位数，毫秒） | 0.005 | 23.446 | — |
| 测试凭据明文出现次数 | 201 | 0 | — |
| 退出码 | 137 | 137 | — |
| 因 OOM 被终止 | true | true | — |
| 首次异常类型 | `MemoryError` | `MemoryError` | — |
| 首次错误时间（UTC） | `2026-12-08T10:00:00.000Z` | `2026-12-08T10:00:00.000Z` | — |

明文残留按预埋的合成凭据逐次计数。脚本同时验证该凭据在两份原始输入中均存在，并从序列化后的诊断响应核对退出码、OOM 标志、异常类名及首次报错时间。

## 开发与构建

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

真实 Windows 验证先通过原生 Named Pipe 请求 Engine，再从独立安装的 wheel 启动服务，逐语言对一个真实 Windows 容器调用全部五个工具。[Windows Docker 工作流](.github/workflows/windows-docker-wheel.yml)

CI 在 Ubuntu 和 macOS 上检查 Python 3.11、3.12、3.13，另有 Windows / Python 3.12 任务。发版工作流用于匹配项目版本的 `v*.*.*` 标签；维护者需在 PyPI 为 GitHub 仓库、工作流和 `pypi` 环境配置 Trusted Publisher。许可证见 [MIT License](LICENSE)。
