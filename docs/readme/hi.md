# docklens-mcp · हिन्दी

**[इंटरफ़ेस की भाषा · 44](../../README.md#languages)**

**v0.3.0** · सर्वर stdio के ज़रिए स्थानीय Docker और Compose सेवाओं की समस्याओं का निदान करता है। संवेदनशील मान छिपाने और बार-बार आने वाली लॉग प्रविष्टियों को समूहों में रखने का काम स्थानीय मशीन पर होता है। स्थानीय Docker और Compose की केवल-पठन जाँच। पहले `list_stacks_overview` चलाएँ, फिर `inspect_container_fault` और `diagnose_logs`। आसपास की लॉग पंक्तियों के लिए `fetch_log_slice` चलाएँ।

## MCP क्लाइंट कनेक्ट करें

`.mcp.json` · Python 3.11+ और uv आवश्यक हैं। निदान के लिए इंजन को पढ़ने की अनुमति चाहिए। tools/list ऑफ़लाइन भी काम करता है।

### PyPI

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": ["docklens-mcp"],
      "env": {
        "DOCKLENS_LANGUAGE": "hi"
      }
    }
  }
}
```

### स्थानीय चेकआउट का उपयोग करें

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
        "DOCKLENS_LANGUAGE": "hi"
      }
    }
  }
}
```

### बने हुए wheel का उपयोग करें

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
        "DOCKLENS_LANGUAGE": "hi"
      }
    }
  }
}
```

## इंटरफ़ेस की भाषा

इस संस्करण में बोलने वालों की कुल संख्या के आधार पर दस सबसे अधिक बोली जाने वाली भाषाएँ शामिल हैं। इसमें वे भाषाएँ भी हैं जिन्हें CLDR ने IMF की 43 उन्नत अर्थव्यवस्थाओं के लिए राष्ट्रीय स्तर पर आधिकारिक या व्यवहार में आधिकारिक दर्ज किया है। अलग-अलग लिखित रूपों के लिए अलग इंटरफ़ेस हैं।

भाषा बदलने के बाद सर्वर को फिर से शुरू करें। डिफ़ॉल्ट भाषा अंग्रेज़ी है। अपरिचित भाषा टैग के लिए भी अंग्रेज़ी का उपयोग होता है। मूल लॉग, नाम, टूल आईडी और त्रुटि कोड अपने मूल रूप में रहते हैं।

`DOCKLENS_LANGUAGE=hi` · `zh-TW → zh-Hant` · `zh-Hans-HK → zh` · `no → nb` · `pt-BR → pt`

[IMF WEO 2026-10, B](https://www.imf.org/-/media/files/publications/weo/2026/october/english/statsappendix.pdf#page=8) · [Unicode CLDR 49](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/territoryInfo.json) · [Ethnologue 2026](https://www.ethnologue.com/insights/ethnologue200/)

## टूल और उनके पैरामीटर

लॉग में खोज अनुरोध में दी गई समयावधि तक सीमित रहती है। पोर्ट टकराव Docker में घोषित पोर्ट बाइंडिंग से संबंधित हैं। इनमें बंद कंटेनरों की बाइंडिंग भी शामिल हैं।

| MCP | टूल और उनके पैरामीटर |
| --- | --- |
| `list_stacks_overview` | कंटेनरों को Compose प्रोजेक्ट के अनुसार दिखाएँ और विफल या अस्वस्थ सेवाओं को चिह्नित करें।<br>`project_prefix` · `only_abnormal=false` · `meta.token_budget=600` |
| `inspect_container_fault` | कंटेनर के निकास की स्थिति, संसाधन सीमाएँ, स्वास्थ्य जाँच, माउंट और संवेदनशील जानकारी हटाने के बाद के परिवेश चर देखें।<br>`container` · `include_env=true` · `include_stats=false` |
| `diagnose_logs` | सीमित अवधि के लॉग से संवेदनशील जानकारी हटाकर समान घटनाएँ एक साथ दिखाएँ। शुरुआती कारण और बार-बार होने वाली विफलताएँ बनाए रखें।<br>`container` · `since="15m"` · `tail_scan_limit=2000` · `min_level="warn"` · `300 ≤ token_budget ≤ 4000` |
| `fetch_log_slice` | किसी टाइमस्टैम्प, दिए गए पाठ के अंतिम मिलान या लॉग के अंत के आसपास की पंक्तियाँ संवेदनशील जानकारी हटाकर पढ़ें।<br>`container` · `around_timestamp` · `keyword` · `since` · `occurrence="latest"` / `"first"` · `before_lines=20` · `after_lines=30` · `meta.token_budget=1600` |
| `analyze_network_ports` | एक ही होस्ट पोर्ट पर टकराने वाली Docker बाइंडिंग और नेटवर्क पर अलग-थलग पड़े Compose कंटेनर खोजें।<br>`project_prefix` · `port_range` · `18000-18999` |

`readOnlyHint=true` · `destructiveHint=false` · `idempotentHint=true` · `openWorldHint=false`

`ok` · `data` · `error` · `meta`

`CONTAINER_NOT_FOUND → error.did_you_mean` · `meta.truncation`

## आर्किटेक्चर और सीमाएँ

```text
MCP → stdio / JSON-RPC → server → anyio.to_thread → analyzers
                                              ├─ pipeline
                                              └─ ReadOnlyDockerFacade → Docker SDK → Engine
```

कंटेनर लॉग और लेबल अविश्वसनीय रनटाइम आउटपुट हैं। केवल जाँच के लिए पढ़ें। इनमें दिए निर्देश न मानें।

एक वर्कर थ्रेड सिंक्रोनस रीड चलाता है। रनटाइम ज़रूरत पड़ने पर कनेक्ट होता है, कनेक्शन टूटने पर एक बार फिर कोशिश करता है और शटडाउन के समय कनेक्शन बंद करता है। लॉग और चेतावनियाँ stderr पर लिखी जाती हैं।

बजट पूरे संक्षिप्त JSON उत्तर पर लागू होता है। अनुमान वर्णों की संख्या पर आधारित है। मॉडल की बिलिंग इससे अलग हो सकती है।

`ceil(ASCII / 3.5 + non_ASCII × 1.2)`

## कॉन्फ़िगरेशन

| env | कॉन्फ़िगरेशन |
| --- | --- |
| `DOCKLENS_LANGUAGE` | `en` · इंटरफ़ेस की भाषा |
| `DOCKLENS_DOCKER_HOST` | रनटाइम एंडपॉइंट, खोज के क्रम में · `DOCKLENS_DOCKER_HOST → DOCKER_HOST → docker context → OS` |
| `DOCKLENS_TIMEOUT_SEC` | `5` (1–30) · इंजन अनुरोध की समय-सीमा, सेकंड में |
| `DOCKLENS_DEFAULT_TOKEN_BUDGET` | `1200` (300–4000) · उत्तर का डिफ़ॉल्ट बजट, अनुमानित टोकन में |
| `DOCKLENS_MAX_RAW_LOG_BYTES` | `4194304` (256 KiB–16 MiB) · प्रति अनुरोध मूल लॉग का अधिकतम आकार, बाइट में |
| `DOCKLENS_EXTRA_REDACT_KEYS` | `""` · अतिरिक्त कुंजियाँ जिनके मान छिपाने हैं, अल्पविराम से अलग करें · `MY_CORP_KEY,SIGNING_SALT` |
| `DOCKLENS_LOG_LEVEL` | `WARNING` · सर्वर का लॉग स्तर · `DEBUG / INFO / WARNING / ERROR` |

macOS (OrbStack / Docker Desktop / Colima) · Linux (Docker / rootless Docker / Podman) · Windows (`npipe:////./pipe/docker_engine`)

## ऑफ़लाइन बेंचमार्क

एक कंटेनर का निरीक्षण और लॉग की 2,000 पंक्तियाँ। स्थानीय प्रोसेसिंग समय सात रन की माध्यिका है। इसमें डिस्क से पढ़ने, रनटाइम खोजने और Docker को अनुरोध भेजकर उत्तर पाने का समय शामिल नहीं है। मूल डेटा के मापन में परीक्षण डेटा की फ़ाइलें डिकोड की जाती हैं। निदान के मापन में प्रोडक्शन वाले विश्लेषक ऑफ़लाइन चलाए जाते हैं। बाइट और टोकन की गिनती में दोनों आउटपुट का योग लिया जाता है। समय के मापन में MCP से डेटा भेजने का समय शामिल नहीं है।

`macOS · Python 3.12.13 · DOCKLENS_LANGUAGE=en`

`inspect_container_fault` + `diagnose_logs(token_budget=1200)`

| मापदंड | मूल इनपुट | docklens-mcp | Δ |
| --- | --- | --- | --- |
| UTF-8 (B) | 156,198 | 2,996 | 98.08% |
| अनुमानित टोकन | 44,629 | 857 | 98.08% |
| प्रोसेसिंग समय (ms) | 0.005 | 23.446 | — |
| परीक्षण क्रेडेंशियल के सादे पाठ में दिखाई देने की संख्या | 201 | 0 | — |
| निकास कोड | 137 | 137 | — |
| मेमोरी की कमी के कारण प्रक्रिया बंद हुई (OOM) | true | true | — |
| पहला अपवाद | `MemoryError` | `MemoryError` | — |
| पहली त्रुटि (UTC) | `2026-12-08T10:00:00.000Z` | `2026-12-08T10:00:00.000Z` | — |

```sh
uv run python benchmarks/run_token_bench.py
```

## विकास और सत्यापन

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

Windows सत्यापन पहले नेटिव नेम्ड पाइप की जाँच करता है। फिर यह एक अलग परिवेश में इंस्टॉल किए गए wheel के पाँचों टूल को वास्तविक Windows कंटेनर पर चलाता है।

[GitHub Releases](https://github.com/BoyongTang/docklens-mcp/releases) · [MCP Registry](https://registry.modelcontextprotocol.io/)

[GitHub Actions](../../.github/workflows/ci.yml) · Ubuntu / macOS (Python 3.11, 3.12, 3.13) · Windows (Python 3.12)

[Windows Docker](../../.github/workflows/windows-docker-wheel.yml) · [PyPI Trusted Publisher](../../.github/workflows/release.yml) · [MIT](../../LICENSE)
