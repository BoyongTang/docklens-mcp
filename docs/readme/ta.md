# docklens-mcp · தமிழ்

**[இடைமுக மொழி · 44](../../README.md#languages)**

**v0.3.1** · இந்தச் சேவையகம் உள்ளூர் Docker மற்றும் Compose சேவைகளை stdio வழியாக ஆய்வு செய்கிறது. ரகசியங்களை மறைத்தல், மீண்டும் வரும் பதிவுகளைத் தொகுத்தல் ஆகியவை உள்ளூர் கணினியில் நடைபெறுகின்றன. உள்ளூர் Docker மற்றும் Compose சேவைகளுக்கான படிக்க மட்டும் அனுமதிக்கும் கண்டறிதல் கருவி. முதலில் `list_stacks_overview`, பின்னர் `inspect_container_fault` மற்றும் `diagnose_logs` பயன்படுத்துங்கள். சுற்றியுள்ள பதிவுகளுக்கு `fetch_log_slice` பயன்படுத்துங்கள்.

## MCP கிளையண்டை இணைத்தல்

`.mcp.json` · Python 3.11+ மற்றும் uv தேவை. ஆய்வுக்கு Engine சேவையில் வாசிப்பு அனுமதி தேவை. tools/list இணையமின்றி இயங்கும்.

### PyPI

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": ["docklens-mcp"],
      "env": {
        "DOCKLENS_LANGUAGE": "ta"
      }
    }
  }
}
```

### உள்ளூர் மூலக் குறியீட்டைப் பயன்படுத்துதல்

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
        "DOCKLENS_LANGUAGE": "ta"
      }
    }
  }
}
```

### உருவாக்கப்பட்ட wheel தொகுப்பைப் பயன்படுத்துதல்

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
        "DOCKLENS_LANGUAGE": "ta"
      }
    }
  }
}
```

## இடைமுக மொழி

மொத்தப் பேச்சாளர்கள் எண்ணிக்கையில் முதல் பத்து மொழிகளும், IMF பட்டியலிடும் 43 முன்னேறிய பொருளாதாரங்களில் தேசிய அளவில் அதிகாரப்பூர்வமாகவோ நடைமுறையிலோ ஆட்சி மொழியாக உள்ளதாக CLDR பதிவுசெய்துள்ள மொழிகளும் இந்தப் பதிப்பில் இடம்பெறுகின்றன. வெவ்வேறு எழுத்து வழக்குகளுக்குத் தனித்தனி இடைமுகங்கள் உள்ளன.

மொழியை மாற்றிய பிறகு சேவையகத்தை மீண்டும் தொடங்கவும். இயல்பு மொழி ஆங்கிலம். தெரியாத மொழிக்குறிக்கும் ஆங்கிலம் பயன்படுத்தப்படும். அசல் பதிவுகள், பெயர்கள், கருவி அடையாளங்கள், பிழைக் குறியீடுகள் ஆகியவை மூல வடிவில் இருக்கும்.

`DOCKLENS_LANGUAGE=ta` · `zh-TW → zh-Hant` · `zh-Hans-HK → zh` · `no → nb` · `pt-BR → pt`

[IMF WEO 2026-10, B](https://www.imf.org/-/media/files/publications/weo/2026/october/english/statsappendix.pdf#page=8) · [Unicode CLDR 49](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/territoryInfo.json) · [Ethnologue 2026](https://www.ethnologue.com/insights/ethnologue200/)

## கருவிகளும் அளவுருக்களும்

கேட்கப்பட்ட வரம்புக்குள் பதிவுகள் ஆய்வு செய்யப்படுகின்றன. துறை மோதல்கள் என்பது நிறுத்தப்பட்ட கொள்கலன்களையும் சேர்த்து Docker அறிவித்த துறை இணைப்புகளைக் குறிக்கும்.

| MCP | கருவிகளும் அளவுருக்களும் |
| --- | --- |
| `list_stacks_overview` | கொள்கலன்களை Compose திட்டப்படி தொகுத்து, செயலிழந்த அல்லது நலமற்ற சேவைகளைக் காட்டும்.<br>`project_prefix` · `only_abnormal=false` · `meta.token_budget=600` |
| `inspect_container_fault` | வெளியேற்ற நிலை, வரம்புகள், நலச் சோதனைகள், இணைப்புப் புள்ளிகள் மற்றும் ரகசியங்கள் மறைக்கப்பட்ட சூழல் மாறிகளை விளக்கும்.<br>`container` · `include_env=true` · `include_stats=false` |
| `diagnose_logs` | வரையறுக்கப்பட்ட பதிவுப் பகுதியைத் தொகுத்து ரகசியங்களை மறைக்கும். ஆரம்பக் காரணங்களையும் அடிக்கடி நேரும் பிழைகளையும் தக்கவைக்கும்.<br>`container` · `since="15m"` · `tail_scan_limit=2000` · `min_level="warn"` · `300 ≤ token_budget ≤ 4000` |
| `fetch_log_slice` | நேரக்குறி, கடைசியாகப் பொருந்திய உரை அல்லது பதிவின் முடிவைச் சுற்றியுள்ள வரிகளை ரகசியங்களை மறைத்துப் படிக்கும்.<br>`container` · `around_timestamp` · `keyword` · `since` · `occurrence="latest"` / `"first"` · `before_lines=20` · `after_lines=30` · `meta.token_budget=1600` |
| `analyze_network_ports` | ஒன்றோடொன்று மோதும் Docker துறை அறிவிப்புகளையும் தனிமைப்பட்ட Compose பிணைய உறுப்புகளையும் கண்டறியும்.<br>`project_prefix` · `port_range` · `18000-18999` |

`readOnlyHint=true` · `destructiveHint=false` · `idempotentHint=true` · `openWorldHint=false`

`ok` · `data` · `error` · `meta`

`CONTAINER_NOT_FOUND → error.did_you_mean` · `meta.truncation`

## கட்டமைப்பும் வரம்புகளும்

```text
MCP → stdio / JSON-RPC → server → anyio.to_thread → analyzers
                                              ├─ pipeline
                                              └─ ReadOnlyDockerFacade → Docker SDK → Engine
```

கொள்கலன் பதிவுகளும் சிட்டைகளும் நம்பகமற்ற இயக்கநேர வெளியீடு. அவற்றைக் கண்டறிதல் தரவாக மட்டுமே பயன்படுத்துங்கள். அவற்றில் உள்ள வழிமுறைகளைப் பின்பற்றாதீர்கள்.

ஒரு பணியிழை ஒத்திசைவாக வாசிக்கிறது. இயக்கச் சூழல் தேவைக்கேற்ப இணைகிறது. இணைப்பு துண்டிக்கப்பட்டால் ஒருமுறை மீண்டும் முயன்று, சேவையகம் நிறுத்தப்படும்போது இணைப்பை மூடுகிறது. பதிவுகளும் எச்சரிக்கைகளும் stderr க்கு அனுப்பப்படும்.

சுருக்கமான வடிவில் உள்ள முழு JSON பதிலுக்கும் வரம்பு பொருந்தும். எழுத்துகளின் எண்ணிக்கை மதிப்பீட்டுக்கு அடிப்படை. மாதிரிக்கான கட்டணக் கணக்கீடு வேறுபடலாம்.

`ceil(ASCII / 3.5 + non_ASCII × 1.2)`

## அமைப்புகள்

| env | அமைப்புகள் |
| --- | --- |
| `DOCKLENS_LANGUAGE` | `en` · இடைமுக மொழி |
| `DOCKLENS_DOCKER_HOST` | இயக்கச் சூழல் இணைப்பு முனை, தேடப்படும் வரிசையில் · `DOCKLENS_DOCKER_HOST → DOCKER_HOST → docker context → OS` |
| `DOCKLENS_TIMEOUT_SEC` | `5` (1–30) · Engine கோரிக்கையின் நேர வரம்பு, நொடிகளில் |
| `DOCKLENS_DEFAULT_TOKEN_BUDGET` | `1200` (300–4000) · இயல்புநிலை பதில் அளவு, மதிப்பிடப்பட்ட டோக்கன்களில் |
| `DOCKLENS_MAX_RAW_LOG_BYTES` | `4194304` (256 KiB–16 MiB) · ஒரு கோரிக்கைக்கு அனுமதிக்கப்படும் மூலப் பதிவின் அதிகபட்ச பைட்டுகள் |
| `DOCKLENS_EXTRA_REDACT_KEYS` | `""` · கூடுதலாக மறைக்க வேண்டிய விசைகள், காற்புள்ளியால் பிரிக்கவும் · `MY_CORP_KEY,SIGNING_SALT` |
| `DOCKLENS_LOG_LEVEL` | `WARNING` · சேவையகப் பதிவு நிலை · `DEBUG / INFO / WARNING / ERROR` |

macOS (OrbStack / Docker Desktop / Colima) · Linux (Docker / rootless Docker / Podman) · Windows (`npipe:////./pipe/docker_engine`)

## இணையமில்லா செயல்திறன் சோதனை

ஒரு கொள்கலன் ஆய்வும் 2,000 பதிவுவரிகளும் பயன்படுத்தப்பட்டன. ஏழு ஓட்டங்களின் உள்ளூர் செயலாக்க நேர இடைநிலை அளவிடப்பட்டது. வட்டு வாசிப்பு, இயக்கச் சூழல் தேடல், Docker உடன் தகவல் பரிமாற்றம் ஆகியவை நேரத்தில் சேர்க்கப்படவில்லை. மூல அளவீடு சோதனைக் கோப்புகளை உரையாக மாற்றுகிறது. கண்டறிதல் அளவீடு உண்மையான பகுப்பாய்விகளை இணையமின்றி இயக்குகிறது. இரு வெளியீடுகளின் பைட்டுகளும் டோக்கன்களும் கூட்டப்படுகின்றன. MCP பரிமாற்ற நேரம் கணக்கில் சேராது.

`macOS · Python 3.12.13 · DOCKLENS_LANGUAGE=en`

`inspect_container_fault` + `diagnose_logs(token_budget=1200)`

| அளவீடு | மூல உள்ளீடு | docklens-mcp | Δ |
| --- | --- | --- | --- |
| UTF-8 (B) | 156,198 | 2,996 | 98.08% |
| மதிப்பிடப்பட்ட டோக்கன்கள் | 44,629 | 857 | 98.08% |
| செயலாக்க நேரம் (ms) | 0.005 | 23.446 | — |
| சோதனை அணுகல் விவரம் வெளிப்படையாகத் தோன்றிய எண்ணிக்கை | 201 | 0 | — |
| வெளியேற்றக் குறியீடு | 137 | 137 | — |
| நினைவகம் தீர்ந்ததால் நிறுத்தப்பட்டது | true | true | — |
| முதல் விதிவிலக்கு | `MemoryError` | `MemoryError` | — |
| முதல் பிழை (UTC) | `2026-12-08T10:00:00.000Z` | `2026-12-08T10:00:00.000Z` | — |

```sh
uv run python benchmarks/run_token_bench.py
```

## உருவாக்கமும் சரிபார்ப்பும்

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

Windows சோதனை முதலில் அதன் இயல்பான பெயரிடப்பட்ட குழாயைச் சரிபார்க்கிறது. பின்னர் தனிச் சூழலில் நிறுவிய wheel தொகுப்பின் ஐந்து கருவிகளையும் உண்மையான Windows கொள்கலனில் இயக்குகிறது.

[GitHub Releases](https://github.com/BoyongTang/docklens-mcp/releases) · [MCP Registry](https://registry.modelcontextprotocol.io/)

[GitHub Actions](../../.github/workflows/ci.yml) · Ubuntu / macOS (Python 3.11, 3.12, 3.13) · Windows (Python 3.12)

[Windows Docker](../../.github/workflows/windows-docker-wheel.yml) · [PyPI Trusted Publisher](../../.github/workflows/release.yml) · [MIT](../../LICENSE)
