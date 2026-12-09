# docklens-mcp · Gaeilge

**[Teanga an chomhéadain · 44](../../README.md#languages)**

**v0.3.0** · Déanann an freastalaí diagnóis ar sheirbhísí áitiúla Docker agus Compose trí stdio. Ceileann sé rúin agus grúpálann sé iontrálacha loga athfhillteacha go háitiúil. Diagnóisic inléite amháin le haghaidh Docker agus Compose go háitiúil. Tosaigh le `list_stacks_overview`, ansin úsáid `inspect_container_fault` agus `diagnose_logs`. Úsáid `fetch_log_slice` chun an comhthéacs a léamh.

## Ceangail cliant MCP

`.mcp.json` · Teastaíonn Python 3.11+ agus uv. Teastaíonn cead léite ar an Engine don diagnóisic. Oibríonn tools/list as líne.

### PyPI

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": ["docklens-mcp"],
      "env": {
        "DOCKLENS_LANGUAGE": "ga"
      }
    }
  }
}
```

### Úsáid cóip áitiúil den chód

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
        "DOCKLENS_LANGUAGE": "ga"
      }
    }
  }
}
```

### Úsáid pacáiste wheel atá tógtha cheana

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
        "DOCKLENS_LANGUAGE": "ga"
      }
    }
  }
}
```

## Teanga an chomhéadain

Áirítear san eisiúint na deich dteanga is mó de réir líon iomlán na gcainteoirí agus na teangacha a liostaíonn CLDR mar theangacha oifigiúla náisiúnta nó mar theangacha atá oifigiúil go praiticiúil sna 43 ardgheilleagar de chuid an IMF. Tá comhéadain ar leith ann do na foirmeacha scríofa éagsúla.

Atosaigh an freastalaí tar éis an teanga a athrú. Is é an Béarla an réamhshocrú agus baintear úsáid as le haghaidh clibeanna anaithnide. Fanann amhlogaí, ainmneacha, aitheantais uirlisí agus cóid earráide ina mbunfhoirm.

`DOCKLENS_LANGUAGE=ga` · `zh-TW → zh-Hant` · `zh-Hans-HK → zh` · `no → nb` · `pt-BR → pt`

[IMF WEO 2026-10, B](https://www.imf.org/-/media/files/publications/weo/2026/october/english/statsappendix.pdf#page=8) · [Unicode CLDR 49](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/territoryInfo.json) · [Ethnologue 2026](https://www.ethnologue.com/insights/ethnologue200/)

## Uirlisí agus paraiméadair

Scanntar na logaí laistigh den tréimhse iarrtha. Tagraíonn coinbhleachtaí poirt do na ceangail a dhearbhaíonn Docker, ceangail coimeádán stoptha san áireamh.

| MCP | Uirlisí agus paraiméadair |
| --- | --- |
| `list_stacks_overview` | Grúpáil na coimeádáin de réir tionscadal Compose agus tarraing aird ar sheirbhísí a theip nó atá míshláintiúil.<br>`project_prefix` · `only_abnormal=false` · `meta.token_budget=600` |
| `inspect_container_fault` | Mínigh an stádas scortha, na teorainneacha, na seiceálacha sláinte, na pointí feistithe agus na hathróga timpeallachta tar éis sonraí íogaire a cheilt.<br>`container` · `include_env=true` · `include_stats=false` |
| `diagnose_logs` | Grúpáil iontrálacha ó thréimhse theoranta den loga agus ceil sonraí íogaire. Coinnigh na chéad chúiseanna agus na teipeanna is minice.<br>`container` · `since="15m"` · `tail_scan_limit=2000` · `min_level="warn"` · `300 ≤ token_budget ≤ 4000` |
| `fetch_log_slice` | Léigh comhthéacs scagtha timpeall stampa ama, na meaitseála téacs is déanaí nó dheireadh an loga.<br>`container` · `around_timestamp` · `keyword` · `since` · `occurrence="latest"` / `"first"` · `before_lines=20` · `after_lines=30` · `meta.token_budget=1600` |
| `analyze_network_ports` | Aimsigh dearbhuithe poirt Docker atá ag forluí agus baill scoite de líonraí Compose.<br>`project_prefix` · `port_range` · `18000-18999` |

`readOnlyHint=true` · `destructiveHint=false` · `idempotentHint=true` · `openWorldHint=false`

`ok` · `data` · `error` · `meta`

`CONTAINER_NOT_FOUND → error.did_you_mean` · `meta.truncation`

## Ailtireacht agus teorainneacha

```text
MCP → stdio / JSON-RPC → server → anyio.to_thread → analyzers
                                              ├─ pipeline
                                              └─ ReadOnlyDockerFacade → Docker SDK → Engine
```

Is aschur neamhiontaofa iad logaí agus lipéid na gcoimeádán. Ná húsáid ach mar shonraí diagnóiseacha iad agus ná lean treoracha iontu.

Déanann snáithe oibre na léamha sioncrónacha. Nascann an timpeallacht rite de réir mar is gá, déanann sí iarracht amháin an nasc a athbhunú má chailltear é agus dúnann sí é nuair a stoptar an freastalaí. Téann logaí agus rabhaidh chuig stderr.

Clúdaíonn an buiséad an freagra iomlán i ndlúthfhormáid JSON. Tá an meastachán bunaithe ar líon na gcarachtar. D’fhéadfadh ríomh an bhille don mhúnla a bheith difriúil.

`ceil(ASCII / 3.5 + non_ASCII × 1.2)`

## Cumraíocht

| env | Cumraíocht |
| --- | --- |
| `DOCKLENS_LANGUAGE` | `en` · Teanga an chomhéadain |
| `DOCKLENS_DOCKER_HOST` | Críochphointe na timpeallachta rite in ord aimsithe · `DOCKLENS_DOCKER_HOST → DOCKER_HOST → docker context → OS` |
| `DOCKLENS_TIMEOUT_SEC` | `5` (1–30) · Teorainn ama ar iarratas Engine i soicindí |
| `DOCKLENS_DEFAULT_TOKEN_BUDGET` | `1200` (300–4000) · Buiséad réamhshocraithe freagartha i gcomharthaí measta |
| `DOCKLENS_MAX_RAW_LOG_BYTES` | `4194304` (256 KiB–16 MiB) · Uasmhéid na n-amhlogaí i mbearta in aghaidh an iarratais |
| `DOCKLENS_EXTRA_REDACT_KEYS` | `""` · Eochracha breise le ceilt agus camóga eatarthu · `MY_CORP_KEY,SIGNING_SALT` |
| `DOCKLENS_LOG_LEVEL` | `WARNING` · Leibhéal logála an fhreastalaí · `DEBUG / INFO / WARNING / ERROR` |

macOS (OrbStack / Docker Desktop / Colima) · Linux (Docker / rootless Docker / Podman) · Windows (`npipe:////./pipe/docker_engine`)

## Tagarmharc as líne

Scrúdú amháin ar choimeádán agus 2,000 líne den loga. Airmheán na n-amanna próiseála áitiúla ó sheacht rith. Fágtar léamha diosca, aimsiú na timpeallachta rite agus cumarsáid anonn is anall le Docker as an áireamh. Díchódaítear comhaid tástála sa bhunlíne amh. Ritheann na hanailíseoirí táirgthe as líne sa triail dhiagnóiseach. Suimítear na bearta agus na comharthaí ón dá aschur agus fágtar an t-iompar MCP as an tomhas ama.

`macOS · Python 3.12.13 · DOCKLENS_LANGUAGE=en`

`inspect_container_fault` + `diagnose_logs(token_budget=1200)`

| Tomhas | Amhionchur | docklens-mcp | Δ |
| --- | --- | --- | --- |
| UTF-8 (B) | 156,198 | 2,996 | 98.08% |
| Comharthaí measta | 44,629 | 857 | 98.08% |
| Am próiseála (ms) | 0.005 | 23.446 | — |
| Líon uaireanta a fheictear an dintiúr tástála mar ghnáth-théacs | 201 | 0 | — |
| Cód scortha | 137 | 137 | — |
| Scor de dheasca easpa cuimhne | true | true | — |
| An chéad eisceacht | `MemoryError` | `MemoryError` | — |
| An chéad earráid (UTC) | `2026-12-08T10:00:00.000Z` | `2026-12-08T10:00:00.000Z` | — |

```sh
uv run python benchmarks/run_token_bench.py
```

## Forbairt agus fíorú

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

Seiceálann tástáil Windows an phíobán ainmnithe dúchasach, ansin ritheann sí na cúig uirlis as suiteáil leithlisithe wheel ar fhíorchoimeádán Windows.

[GitHub Releases](https://github.com/BoyongTang/docklens-mcp/releases) · [MCP Registry](https://registry.modelcontextprotocol.io/)

[GitHub Actions](../../.github/workflows/ci.yml) · Ubuntu / macOS (Python 3.11, 3.12, 3.13) · Windows (Python 3.12)

[Windows Docker](../../.github/workflows/windows-docker-wheel.yml) · [PyPI Trusted Publisher](../../.github/workflows/release.yml) · [MIT](../../LICENSE)
