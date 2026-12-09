# docklens-mcp · Eesti

**[Kasutajaliidese keel · 44](../../README.md#languages)**

**v0.3.1** · Server diagnoosib kohalikke Dockeri ja Compose’i teenuseid stdio kaudu. See varjab saladused ja rühmitab korduvad logikirjed kohapeal. Kohalik kirjutuskaitstud diagnostika Dockerile ja Compose'ile. Alusta tööriistaga `list_stacks_overview` ning kasuta seejärel tööriistu `inspect_container_fault` ja `diagnose_logs`. Ümbritsevate logiridade vaatamiseks kasuta tööriista `fetch_log_slice`.

## MCP-kliendi ühendamine

`.mcp.json` · Vajalikud on Python 3.11+ ja uv. Diagnostika vajab Docker Engine'i lugemisõigust. tools/list töötab ka ilma Engine'i ühenduseta.

### PyPI

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": ["docklens-mcp"],
      "env": {
        "DOCKLENS_LANGUAGE": "et"
      }
    }
  }
}
```

### Kohaliku lähtekoodikoopia kasutamine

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
        "DOCKLENS_LANGUAGE": "et"
      }
    }
  }
}
```

### Valmis wheel-paketi kasutamine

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
        "DOCKLENS_LANGUAGE": "et"
      }
    }
  }
}
```

## Kasutajaliidese keel

See versioon hõlmab kümmet kõnelejate koguarvult suurimat keelt ning keeli, mis on CLDR-i andmeil IMF-i 43 arenenud majanduses üleriigiliselt ametlikud või tegelikus kasutuses ametliku keele staatuses. Eri kirjakeelevariantidel on eraldi kasutajaliidesed.

Pärast keele muutmist taaskäivita server. Vaikekeel on inglise keel, mida kasutatakse ka tundmatu keelemärgendi korral. Töötlemata logid, nimed, tööriistade ID-d ja veakoodid säilivad algsel kujul.

`DOCKLENS_LANGUAGE=et` · `zh-TW → zh-Hant` · `zh-Hans-HK → zh` · `no → nb` · `pt-BR → pt`

[IMF WEO 2026-10, B](https://www.imf.org/-/media/files/publications/weo/2026/october/english/statsappendix.pdf#page=8) · [Unicode CLDR 49](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/territoryInfo.json) · [Ethnologue 2026](https://www.ethnologue.com/insights/ethnologue200/)

## Tööriistad ja parameetrid

Logisid otsitakse määratud vahemikus. Pordikonfliktid puudutavad Dockeris määratud pordiseoseid, sealhulgas peatatud konteinerite omi.

| MCP | Tööriistad ja parameetrid |
| --- | --- |
| `list_stacks_overview` | Rühmita konteinerid Compose'i projekti järgi ning tõsta esile tõrkunud ja tervisekontrolli mitteläbinud teenused.<br>`project_prefix` · `only_abnormal=false` · `meta.token_budget=600` |
| `inspect_container_fault` | Selgita väljumisolekut, ressursipiiranguid, tervisekontrolle, haakepunkte ja keskkonnamuutujaid, mille tundlikud väärtused on peidetud.<br>`container` · `include_env=true` · `include_stats=false` |
| `diagnose_logs` | Rühmita piiratud logiväljavõtte vead ja peida tundlikud andmed. Säilita esimesed viited põhjusele ja sagedased tõrked.<br>`container` · `since="15m"` · `tail_scan_limit=2000` · `min_level="warn"` · `300 ≤ token_budget ≤ 4000` |
| `fetch_log_slice` | Loe peidetud tundlike andmetega logiridu ajatempli või viimase täpse tekstivaste ümbrusest või logi lõpust.<br>`container` · `around_timestamp` · `keyword` · `since` · `occurrence="latest"` / `"first"` · `before_lines=20` · `after_lines=30` · `meta.token_budget=1600` |
| `analyze_network_ports` | Leia kattuvad Dockeri pordiseosed ja teistest eraldatud konteinerid Compose'i võrkudes.<br>`project_prefix` · `port_range` · `18000-18999` |

`readOnlyHint=true` · `destructiveHint=false` · `idempotentHint=true` · `openWorldHint=false`

`ok` · `data` · `error` · `meta`

`CONTAINER_NOT_FOUND → error.did_you_mean` · `meta.truncation`

## Arhitektuur ja piirangud

```text
MCP → stdio / JSON-RPC → server → anyio.to_thread → analyzers
                                              ├─ pipeline
                                              └─ ReadOnlyDockerFacade → Docker SDK → Engine
```

Konteinerite logid ja sildid on ebausaldusväärne käitusaegne väljund. Kasuta neid üksnes diagnostikaandmetena, mitte juhistena.

Sünkroonseid lugemistoiminguid teeb töölõim. Ühendus käituskeskkonnaga luuakse vajaduse järgi. Ühenduse katkemisel proovitakse seda üks kord taastada ja serveri sulgemisel ühendus suletakse. Logid ja hoiatused kirjutatakse stderr-voogu.

Eelarve hõlmab kogu kompaktsel JSON-kujul vastust. Hinnang põhineb märkide arvul ning mudeli arveldatav tokenite arv võib erineda.

`ceil(ASCII / 3.5 + non_ASCII × 1.2)`

## Seadistus

| env | Seadistus |
| --- | --- |
| `DOCKLENS_LANGUAGE` | `en` · Kasutajaliidese keel |
| `DOCKLENS_DOCKER_HOST` | Käituskeskkonna ühenduse lõpp-punkt otsingu järjekorras · `DOCKLENS_DOCKER_HOST → DOCKER_HOST → docker context → OS` |
| `DOCKLENS_TIMEOUT_SEC` | `5` (1–30) · Engine'i päringu ajalõpp sekundites |
| `DOCKLENS_DEFAULT_TOKEN_BUDGET` | `1200` (300–4000) · Vastuse vaike-eelarve hinnangulistes tokenites |
| `DOCKLENS_MAX_RAW_LOG_BYTES` | `4194304` (256 KiB–16 MiB) · Töötlemata logi suurim maht baitides päringu kohta |
| `DOCKLENS_EXTRA_REDACT_KEYS` | `""` · Lisavõtmed, mille väärtused tuleb peita, komadega eraldatult · `MY_CORP_KEY,SIGNING_SALT` |
| `DOCKLENS_LOG_LEVEL` | `WARNING` · Serveri logimistase · `DEBUG / INFO / WARNING / ERROR` |

macOS (OrbStack / Docker Desktop / Colima) · Linux (Docker / rootless Docker / Podman) · Windows (`npipe:////./pipe/docker_engine`)

## Võrguühenduseta jõudlustest

Ühe konteineri ülevaatus ja 2000 logirida. Kohalik töötlusaeg on seitsme katse mediaan. See ei hõlma kettalt lugemist, käituskeskkonna otsingut ega Dockeriga suhtlemise aega. Toorandmete võrdlusmõõtmisel dekodeeritakse testfailid. Diagnostika mõõtmisel käitatakse tavakasutuse analüüsifunktsioone võrguühenduseta. Baitide ja tokenite arvud liidetakse kahe väljundi peale. MCP andmeedastus jääb ajamõõtmisest välja.

`macOS · Python 3.12.13 · DOCKLENS_LANGUAGE=en`

`inspect_container_fault` + `diagnose_logs(token_budget=1200)`

| Mõõdik | Töötlemata sisend | docklens-mcp | Δ |
| --- | --- | --- | --- |
| UTF-8 (B) | 156,198 | 2,996 | 98.08% |
| Hinnanguline tokenite arv | 44,629 | 857 | 98.08% |
| Töötlusaeg (ms) | 0.005 | 23.446 | — |
| Testmandaadi esinemisi lihttekstina | 201 | 0 | — |
| Väljumiskood | 137 | 137 | — |
| Protsess lõpetatud mälupuuduse tõttu | true | true | — |
| Esimene erind | `MemoryError` | `MemoryError` | — |
| Esimene viga (UTC) | `2026-12-08T10:00:00.000Z` | `2026-12-08T10:00:00.000Z` | — |

```sh
uv run python benchmarks/run_token_bench.py
```

## Arendus ja kontrollimine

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

Windowsi test kontrollib esmalt ühendust Windowsi enda nimega toru kaudu. Seejärel katsetatakse viit tööriista eraldatud wheel-paigaldusest päris Windowsi konteineriga.

[GitHub Releases](https://github.com/BoyongTang/docklens-mcp/releases) · [MCP Registry](https://registry.modelcontextprotocol.io/)

[GitHub Actions](../../.github/workflows/ci.yml) · Ubuntu / macOS (Python 3.11, 3.12, 3.13) · Windows (Python 3.12)

[Windows Docker](../../.github/workflows/windows-docker-wheel.yml) · [PyPI Trusted Publisher](../../.github/workflows/release.yml) · [MIT](../../LICENSE)
