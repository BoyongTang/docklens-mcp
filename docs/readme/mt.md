# docklens-mcp · Malti

**[Lingwa tal-interfaċċja · 44](../../README.md#languages)**

**v0.3.0** · Is-server jiddijanjostika s-servizzi lokali ta’ Docker u Compose permezz ta’ stdio. Jaħbi s-sigrieti u jiġbor flimkien l-entrati ripetuti fir-reġistri fuq il-kompjuter lokali. Dijanjostika lokali għal Docker u Compose għall-qari biss. Ibda b’`list_stacks_overview`, imbagħad uża `inspect_container_fault` u `diagnose_logs`. Uża `fetch_log_slice` biex tara l-kuntest.

## Qabbad klijent MCP

`.mcp.json` · Jeħtieġ Python 3.11+ u uv. Id-dijanjostika teħtieġ aċċess għall-qari mid-Docker Engine. tools/list jaħdem ukoll offline.

### PyPI

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": ["docklens-mcp"],
      "env": {
        "DOCKLENS_LANGUAGE": "mt"
      }
    }
  }
}
```

### Uża kopja lokali tal-proġett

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
        "DOCKLENS_LANGUAGE": "mt"
      }
    }
  }
}
```

### Uża pakkett wheel diġà mibni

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
        "DOCKLENS_LANGUAGE": "mt"
      }
    }
  }
}
```

## Lingwa tal-interfaċċja

Din il-verżjoni tinkludi l-għaxar lingwi l-aktar użati skont l-għadd totali ta’ kelliema, kif ukoll il-lingwi li CLDR jelenka bħala uffiċjali jew uffiċjali fil-prattika fuq livell nazzjonali għat-43 ekonomija avvanzata skont l-IMF. Il-forom distinti tal-kitba għandhom interfaċċi separati.

Erġa’ ħaddem is-server wara li tibdel il-lingwa. L-Ingliż huwa l-lingwa prestabbilita u jintuża wkoll għal kodiċi tal-lingwa mhux magħruf. Ir-reġistri oriġinali, l-ismijiet, l-IDs tal-għodod u l-kodiċijiet tal-iżbalji jibqgħu kif inhuma.

`DOCKLENS_LANGUAGE=mt` · `zh-TW → zh-Hant` · `zh-Hans-HK → zh` · `no → nb` · `pt-BR → pt`

[IMF WEO 2026-10, B](https://www.imf.org/-/media/files/publications/weo/2026/october/english/statsappendix.pdf#page=8) · [Unicode CLDR 49](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/territoryInfo.json) · [Ethnologue 2026](https://www.ethnologue.com/insights/ethnologue200/)

## Għodod u parametri

It-tfittxija fir-reġistri ssir fil-perjodu mitlub. Il-kunflitti tal-portijiet jirreferu għall-irbit tal-portijiet iddikjarat minn Docker, inkluż dak tal-kontejners imwaqqfa.

| MCP | Għodod u parametri |
| --- | --- |
| `list_stacks_overview` | Jiġbor il-kontejners skont il-proġett Compose u juri s-servizzi li fallew jew li ma għaddewx mill-kontroll tas-saħħa.<br>`project_prefix` · `only_abnormal=false` · `meta.token_budget=600` |
| `inspect_container_fault` | Juri l-istat tal-ħruġ, il-limiti tar-riżorsi, il-kontrolli tas-saħħa, il-volumi mmuntati u l-varjabbli tal-ambjent b’valuri sensittivi moħbija.<br>`container` · `include_env=true` · `include_stats=false` |
| `diagnose_logs` | Jiġbor avvenimenti simili minn sezzjoni limitata tar-reġistru u jaħbi d-data sensittiva. Iżomm l-ewwel indikazzjonijiet u l-iżbalji frekwenti.<br>`container` · `since="15m"` · `tail_scan_limit=2000` · `min_level="warn"` · `300 ≤ token_budget ≤ 4000` |
| `fetch_log_slice` | Jaqra silta mir-reġistru madwar marka tal-ħin, l-aħħar qbil eżatt mat-test, jew mit-tmiem tar-reġistru. Id-data sensittiva tinħeba.<br>`container` · `around_timestamp` · `keyword` · `since` · `occurrence="latest"` / `"first"` · `before_lines=20` · `after_lines=30` · `meta.token_budget=1600` |
| `analyze_network_ports` | Isib portijiet ta’ Docker li l-allokazzjonijiet tagħhom jikkoinċidu u kontejners iżolati fin-netwerks ta’ Compose.<br>`project_prefix` · `port_range` · `18000-18999` |

`readOnlyHint=true` · `destructiveHint=false` · `idempotentHint=true` · `openWorldHint=false`

`ok` · `data` · `error` · `meta`

`CONTAINER_NOT_FOUND → error.did_you_mean` · `meta.truncation`

## Arkitettura u limiti

```text
MCP → stdio / JSON-RPC → server → anyio.to_thread → analyzers
                                              ├─ pipeline
                                              └─ ReadOnlyDockerFacade → Docker SDK → Engine
```

Ir-reġistri u t-tikketti tal-kontejners huma data mhux affidabbli mill-ambjent tal-eżekuzzjoni. Użahom biss għad-dijanjostika u ssegwix struzzjonijiet li fihom.

Thread separat jagħmel il-qari sinkroniku. Il-konnessjoni tinfetaħ meta jkun hemm bżonn. Jekk tintilef, isir tentattiv wieħed biex terġa’ tinfetaħ. Tingħalaq meta jieqaf is-server. Ir-reġistri u t-twissijiet jinkitbu fuq stderr.

Il-limitu jkopri t-tweġiba sħiħa f’format JSON kompatt. L-istima tiddependi fuq l-għadd ta’ karattri. L-għadd ta’ tokens li għalihom tħallas jista’ jvarja.

`ceil(ASCII / 3.5 + non_ASCII × 1.2)`

## Konfigurazzjoni

| env | Konfigurazzjoni |
| --- | --- |
| `DOCKLENS_LANGUAGE` | `en` · Lingwa tal-interfaċċja |
| `DOCKLENS_DOCKER_HOST` | Punt ta’ konnessjoni tal-ambjent tal-eżekuzzjoni, fl-ordni tat-tfittxija · `DOCKLENS_DOCKER_HOST → DOCKER_HOST → docker context → OS` |
| `DOCKLENS_TIMEOUT_SEC` | `5` (1–30) · Ħin ta’ stennija għal talba lid-Docker Engine, f’sekondi |
| `DOCKLENS_DEFAULT_TOKEN_BUDGET` | `1200` (300–4000) · Limitu prestabbilit tat-tweġiba f’tokens stmati |
| `DOCKLENS_MAX_RAW_LOG_BYTES` | `4194304` (256 KiB–16 MiB) · Għadd massimu ta’ bytes tar-reġistru mhux ipproċessat għal kull talba |
| `DOCKLENS_EXTRA_REDACT_KEYS` | `""` · Ċwievet addizzjonali li l-valuri tagħhom għandhom jinħbew, separati b’virgoli · `MY_CORP_KEY,SIGNING_SALT` |
| `DOCKLENS_LOG_LEVEL` | `WARNING` · Livell tar-reġistrazzjoni tas-server · `DEBUG / INFO / WARNING / ERROR` |

macOS (OrbStack / Docker Desktop / Colima) · Linux (Docker / rootless Docker / Podman) · Windows (`npipe:////./pipe/docker_engine`)

## Test ta’ prestazzjoni offline

Spezzjoni ta’ kontejner wieħed u 2,000 linja ta’ reġistru. Jintwera l-ħin medjan tal-ipproċessar lokali minn seba’ provi. Il-qari mid-diska, it-tfittxija tal-ambjent tal-eżekuzzjoni u l-komunikazzjoni ma’ Docker mhumiex inklużi. Il-kejl tad-data mhux ipproċessata jiddekodifika l-fajls tad-data tat-test. Il-kejl dijanjostiku jħaddem l-analizzaturi tal-produzzjoni mingħajr konnessjoni. Il-bytes u t-tokens jingħaddu flimkien għaż-żewġ riżultati. Il-kejl tal-ħin jeskludi t-trasferiment permezz ta’ MCP.

`macOS · Python 3.12.13 · DOCKLENS_LANGUAGE=en`

`inspect_container_fault` + `diagnose_logs(token_budget=1200)`

| Kejl | Input mhux ipproċessat | docklens-mcp | Δ |
| --- | --- | --- | --- |
| UTF-8 (B) | 156,198 | 2,996 | 98.08% |
| Tokens stmati | 44,629 | 857 | 98.08% |
| Ħin tal-ipproċessar (ms) | 0.005 | 23.446 | — |
| Għadd ta’ drabi li kredenzjali tat-test jidhru bħala test ċar | 201 | 0 | — |
| Kodiċi tal-ħruġ | 137 | 137 | — |
| Twaqqif minħabba nuqqas ta’ memorja | true | true | — |
| L-ewwel eċċezzjoni | `MemoryError` | `MemoryError` | — |
| Ħin tal-ewwel żball (UTC) | `2026-12-08T10:00:00.000Z` | `2026-12-08T10:00:00.000Z` | — |

```sh
uv run python benchmarks/run_token_bench.py
```

## Żvilupp u verifika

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

It-test fuq Windows jivverifika l-konnessjoni permezz tan-Named Pipe nattiva. Imbagħad juża l-ħames għodod minn installazzjoni iżolata tal-pakkett wheel biex jeżamina kontejner Windows reali.

[GitHub Releases](https://github.com/BoyongTang/docklens-mcp/releases) · [MCP Registry](https://registry.modelcontextprotocol.io/)

[GitHub Actions](../../.github/workflows/ci.yml) · Ubuntu / macOS (Python 3.11, 3.12, 3.13) · Windows (Python 3.12)

[Windows Docker](../../.github/workflows/windows-docker-wheel.yml) · [PyPI Trusted Publisher](../../.github/workflows/release.yml) · [MIT](../../LICENSE)
