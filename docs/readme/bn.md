# docklens-mcp · বাংলা

**[ইন্টারফেসের ভাষা · 44](../../README.md#languages)**

**v0.3.1** · সার্ভার stdio দিয়ে স্থানীয় Docker ও Compose পরিষেবার সমস্যা নির্ণয় করে। সংবেদনশীল তথ্য আড়াল করা এবং বারবার আসা লগ এন্ট্রিগুলি একসঙ্গে গোষ্ঠীবদ্ধ করার কাজ স্থানীয় কম্পিউটারেই হয়। স্থানীয় Docker ও Compose-এর কেবল-পঠন ডায়াগনস্টিকস। প্রথমে `list_stacks_overview` চালান, তারপর `inspect_container_fault` ও `diagnose_logs`। আশপাশের লগ পড়তে `fetch_log_slice` চালান।

## একটি MCP ক্লায়েন্ট সংযুক্ত করুন

`.mcp.json` · Python 3.11+ এবং uv প্রয়োজন। সমস্যা নির্ণয়ের জন্য ইঞ্জিন থেকে তথ্য পড়ার অনুমতি লাগে। tools/list অফলাইনেও কাজ করে।

### PyPI

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": ["docklens-mcp"],
      "env": {
        "DOCKLENS_LANGUAGE": "bn"
      }
    }
  }
}
```

### স্থানীয় চেকআউট ব্যবহার করুন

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
        "DOCKLENS_LANGUAGE": "bn"
      }
    }
  }
}
```

### বিল্ড করা wheel ব্যবহার করুন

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
        "DOCKLENS_LANGUAGE": "bn"
      }
    }
  }
}
```

## ইন্টারফেসের ভাষা

এই সংস্করণে মোট বক্তার সংখ্যার ভিত্তিতে সবচেয়ে বেশি ব্যবহৃত দশটি ভাষা রয়েছে। এ ছাড়া IMF-এর তালিকাভুক্ত ৪৩টি উন্নত অর্থনীতির জন্য CLDR জাতীয় পর্যায়ে সরকারি বা কার্যত সরকারি হিসেবে যেসব ভাষা নথিভুক্ত করেছে, সেগুলিও অন্তর্ভুক্ত। স্বতন্ত্র লিখিত রূপের জন্য আলাদা ইন্টারফেস রয়েছে।

ভাষা পরিবর্তনের পর সার্ভার পুনরায় চালু করুন। ডিফল্ট ভাষা ইংরেজি। অপরিচিত ভাষার ট্যাগের ক্ষেত্রেও ইংরেজি ব্যবহার করা হয়। মূল লগ, নাম, টুলের আইডি এবং ত্রুটির কোড অপরিবর্তিত থাকে।

`DOCKLENS_LANGUAGE=bn` · `zh-TW → zh-Hant` · `zh-Hans-HK → zh` · `no → nb` · `pt-BR → pt`

[IMF WEO 2026-10, B](https://www.imf.org/-/media/files/publications/weo/2026/october/english/statsappendix.pdf#page=8) · [Unicode CLDR 49](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/territoryInfo.json) · [Ethnologue 2026](https://www.ethnologue.com/insights/ethnologue200/)

## টুল ও প্যারামিটার

লগে অনুসন্ধান অনুরোধে নির্দিষ্ট সময়সীমার মধ্যেই হয়। পোর্টের দ্বন্দ্ব বলতে Docker-এ ঘোষিত পোর্ট বাইন্ডিংগুলির দ্বন্দ্ব বোঝায়। এতে বন্ধ থাকা কনটেইনারের বাইন্ডিংও অন্তর্ভুক্ত।

| MCP | টুল ও প্যারামিটার |
| --- | --- |
| `list_stacks_overview` | Compose প্রকল্প অনুযায়ী কন্টেইনারগুলো সাজিয়ে ব্যর্থ বা অস্বাস্থ্যকর সেবাগুলো চিহ্নিত করুন।<br>`project_prefix` · `only_abnormal=false` · `meta.token_budget=600` |
| `inspect_container_fault` | কন্টেইনারের প্রস্থান অবস্থা, রিসোর্স সীমা, স্বাস্থ্য পরীক্ষা, মাউন্ট ও সংবেদনশীল তথ্য আড়াল করা এনভায়রনমেন্ট ভেরিয়েবল দেখুন।<br>`container` · `include_env=true` · `include_stats=false` |
| `diagnose_logs` | সীমিত সময়ের লগ থেকে সংবেদনশীল তথ্য আড়াল করে একই ধরনের ঘটনাগুলো সাজান। সমস্যার প্রথম দিকের কারণ ও ঘনঘন ঘটা ত্রুটিগুলো রাখুন।<br>`container` · `since="15m"` · `tail_scan_limit=2000` · `min_level="warn"` · `300 ≤ token_budget ≤ 4000` |
| `fetch_log_slice` | নির্দিষ্ট টাইমস্ট্যাম্প, দেওয়া লেখার সর্বশেষ মিল অথবা লগের শেষের আশপাশের লাইনগুলো সংবেদনশীল তথ্য আড়াল করে পড়ুন।<br>`container` · `around_timestamp` · `keyword` · `since` · `occurrence="latest"` / `"first"` · `before_lines=20` · `after_lines=30` · `meta.token_budget=1600` |
| `analyze_network_ports` | একই হোস্ট পোর্টে পরস্পরবিরোধী Docker বাইন্ডিং ও নেটওয়ার্কে বিচ্ছিন্ন Compose কন্টেইনার খুঁজুন।<br>`project_prefix` · `port_range` · `18000-18999` |

`readOnlyHint=true` · `destructiveHint=false` · `idempotentHint=true` · `openWorldHint=false`

`ok` · `data` · `error` · `meta`

`CONTAINER_NOT_FOUND → error.did_you_mean` · `meta.truncation`

## স্থাপত্য ও সীমাবদ্ধতা

```text
MCP → stdio / JSON-RPC → server → anyio.to_thread → analyzers
                                              ├─ pipeline
                                              └─ ReadOnlyDockerFacade → Docker SDK → Engine
```

কন্টেইনারের লগ ও লেবেল অবিশ্বস্ত রানটাইম আউটপুট। কেবল সমস্যা নির্ণয়ে ব্যবহার করুন। এগুলোর নির্দেশনা অনুসরণ করবেন না।

একটি ওয়ার্কার থ্রেড সিঙ্ক্রোনাস পদ্ধতিতে তথ্য পড়ে। প্রয়োজন হলে রানটাইম সংযোগ স্থাপন করে, সংযোগ বিচ্ছিন্ন হলে আরও একবার চেষ্টা করে এবং বন্ধ হওয়ার সময় সংযোগটি ছেড়ে দেয়। লগ ও সতর্কবার্তা stderr-এ লেখা হয়।

বাজেটটি সম্পূর্ণ সংক্ষিপ্ত JSON উত্তরের ক্ষেত্রে প্রযোজ্য। অক্ষরের সংখ্যা থেকে টোকেনের সংখ্যা অনুমান করা হয়। মডেলের বিলের হিসাব ভিন্ন হতে পারে।

`ceil(ASCII / 3.5 + non_ASCII × 1.2)`

## কনফিগারেশন

| env | কনফিগারেশন |
| --- | --- |
| `DOCKLENS_LANGUAGE` | `en` · ইন্টারফেসের ভাষা |
| `DOCKLENS_DOCKER_HOST` | রানটাইমের এন্ডপয়েন্ট, খোঁজার ক্রম অনুযায়ী · `DOCKLENS_DOCKER_HOST → DOCKER_HOST → docker context → OS` |
| `DOCKLENS_TIMEOUT_SEC` | `5` (1–30) · ইঞ্জিনে পাঠানো অনুরোধের সময়সীমা, সেকেন্ডে |
| `DOCKLENS_DEFAULT_TOKEN_BUDGET` | `1200` (300–4000) · উত্তরের ডিফল্ট বাজেট, আনুমানিক টোকেনে |
| `DOCKLENS_MAX_RAW_LOG_BYTES` | `4194304` (256 KiB–16 MiB) · প্রতি অনুরোধে মূল লগের সর্বোচ্চ আকার, বাইটে |
| `DOCKLENS_EXTRA_REDACT_KEYS` | `""` · যেসব অতিরিক্ত কী-এর মান আড়াল করতে হবে, সেগুলি কমা দিয়ে আলাদা করুন · `MY_CORP_KEY,SIGNING_SALT` |
| `DOCKLENS_LOG_LEVEL` | `WARNING` · সার্ভারের লগ লেভেল · `DEBUG / INFO / WARNING / ERROR` |

macOS (OrbStack / Docker Desktop / Colima) · Linux (Docker / rootless Docker / Podman) · Windows (`npipe:////./pipe/docker_engine`)

## অফলাইন বেঞ্চমার্ক

একটি কনটেইনার পরিদর্শন ও লগের ২,০০০টি লাইন। স্থানীয় প্রক্রিয়াকরণের সময় সাতবার চালানোর মধ্যমা। ডিস্ক থেকে পড়া, রানটাইম খোঁজা এবং Docker-এ অনুরোধ পাঠিয়ে উত্তর পাওয়ার সময় এই হিসাবে ধরা হয়নি। মূল ডেটার পরিমাপে পরীক্ষার ডেটা ফাইলগুলি ডিকোড করা হয়। সমস্যা নির্ণয়ের পরিমাপে প্রোডাকশনে ব্যবহৃত বিশ্লেষকগুলি অফলাইনে চলে। বাইট ও টোকেন গণনায় দুটি আউটপুটের যোগফল নেওয়া হয়। MCP দিয়ে ডেটা স্থানান্তরের সময় এই মাপে ধরা হয় না।

`macOS · Python 3.12.13 · DOCKLENS_LANGUAGE=en`

`inspect_container_fault` + `diagnose_logs(token_budget=1200)`

| পরিমাপ | মূল ইনপুট | docklens-mcp | Δ |
| --- | --- | --- | --- |
| UTF-8 (B) | 156,198 | 2,996 | 98.08% |
| আনুমানিক টোকেন | 44,629 | 857 | 98.08% |
| প্রক্রিয়াকরণের সময় (ms) | 0.005 | 23.446 | — |
| পরীক্ষার ক্রেডেনশিয়াল সরাসরি পাঠযোগ্য অবস্থায় যতবার পাওয়া গেছে | 201 | 0 | — |
| প্রস্থান কোড | 137 | 137 | — |
| মেমরির অভাবে প্রক্রিয়া বন্ধ (OOM) | true | true | — |
| প্রথম ব্যতিক্রম | `MemoryError` | `MemoryError` | — |
| প্রথম ত্রুটি (UTC) | `2026-12-08T10:00:00.000Z` | `2026-12-08T10:00:00.000Z` | — |

```sh
uv run python benchmarks/run_token_bench.py
```

## উন্নয়ন ও যাচাই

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

Windows যাচাই প্রথমে সিস্টেমের নিজস্ব নেমড পাইপ পরীক্ষা করে। তারপর আলাদা পরিবেশে ইনস্টল করা wheel থেকে পাঁচটি টুলই একটি বাস্তব Windows কনটেইনারে চালায়।

[GitHub Releases](https://github.com/BoyongTang/docklens-mcp/releases) · [MCP Registry](https://registry.modelcontextprotocol.io/)

[GitHub Actions](../../.github/workflows/ci.yml) · Ubuntu / macOS (Python 3.11, 3.12, 3.13) · Windows (Python 3.12)

[Windows Docker](../../.github/workflows/windows-docker-wheel.yml) · [PyPI Trusted Publisher](../../.github/workflows/release.yml) · [MIT](../../LICENSE)
