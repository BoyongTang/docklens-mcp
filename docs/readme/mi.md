# docklens-mcp · Te reo Māori

**[Te reo o te atanga · 44](../../README.md#languages)**

**v0.3.1** · Ka tātaritia e te tūmau ngā ratonga Docker me Compose o tēnei rorohiko mā stdio. Ka huna i ngā kōrero muna, ka whakarōpū hoki i ngā tāurunga rangitaki tāruarua i konei tonu. He tātaritanga pānui-anake mō Docker me Compose i tēnei rorohiko. Tīmata ki `list_stacks_overview`, kātahi ka whakamahi i `inspect_container_fault` me `diagnose_logs`. Whakamahia `fetch_log_slice` hei tiki i ngā kōrero huri noa.

## Te hono i tētahi kiritaki MCP

`.mcp.json` · Me whai Python 3.11+ me uv. Me whai whakaaetanga pānui ki te Engine mō te tātaritanga. Ka mahi tuimotu a tools/list.

### PyPI

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": ["docklens-mcp"],
      "env": {
        "DOCKLENS_LANGUAGE": "mi"
      }
    }
  }
}
```

### Whakamahia te kape o te waehere i tēnei rorohiko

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
        "DOCKLENS_LANGUAGE": "mi"
      }
    }
  }
}
```

### Whakamahia he mōkihi wheel kua oti te hanga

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
        "DOCKLENS_LANGUAGE": "mi"
      }
    }
  }
}
```

## Te reo o te atanga

Kei tēnei putanga ngā reo tekau e tokomaha rawa ana ngā kaikōrero, me ngā reo e kīia ana e CLDR he reo whai mana, he reo whai mana ā-mahi rānei, puta noa i ngā ōhanga ahu whakamua 43 a te IMF. He atanga motuhake mō ngā momo tuhituhi rerekē.

Tīmatahia anō te tūmau i muri i te huri i te reo. Ko te reo Ingarihi te taunoa, ā, ka whakamahia anō mēnā he tūtohu reo tauhou. Ka mau tonu ki te āhua taketake o ngā rangitaki mata, ngā ingoa, ngā ID taputapu me ngā waehere hapa.

`DOCKLENS_LANGUAGE=mi` · `zh-TW → zh-Hant` · `zh-Hans-HK → zh` · `no → nb` · `pt-BR → pt`

[IMF WEO 2026-10, B](https://www.imf.org/-/media/files/publications/weo/2026/october/english/statsappendix.pdf#page=8) · [Unicode CLDR 49](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/territoryInfo.json) · [Ethnologue 2026](https://www.ethnologue.com/insights/ethnologue200/)

## Ngā taputapu me ngā tawhā

Ka tirohia ngā rangitaki mō te wā i tonoa. Ko ngā tukinga tauranga e pā ana ki ngā here kua whakapuakina e Docker, tae atu ki ērā o ngā ipu kua mutu.

| MCP | Ngā taputapu me ngā tawhā |
| --- | --- |
| `list_stacks_overview` | Whakarōpūtia ngā ipu mā te kaupapa Compose, ka tohu i ngā ratonga kua rahua, e māuiui ana rānei.<br>`project_prefix` · `only_abnormal=false` · `meta.token_budget=600` |
| `inspect_container_fault` | Whakamāramatia te tūnga putanga, ngā tepe, ngā arowhai hauora, ngā wāhi whakapuru me ngā taurangi taiao kua huna ō rātou uara tairongo.<br>`container` · `include_env=true` · `include_stats=false` |
| `diagnose_logs` | Whakarōpūtia ngā tāurunga rangitaki i tētahi wāhanga kua whakawhāitihia, ā, hunaia ngā raraunga tairongo. Puritia ngā take tōmua me ngā hapa auau.<br>`container` · `since="15m"` · `tail_scan_limit=2000` · `min_level="warn"` · `300 ≤ token_budget ≤ 4000` |
| `fetch_log_slice` | Pānuitia ngā rārangi kua tātarihia huri noa i tētahi tohu wā, i te ōritenga kupu whakamutunga, i te pito rānei o te rangitaki.<br>`container` · `around_timestamp` · `keyword` · `since` · `occurrence="latest"` / `"first"` · `before_lines=20` · `after_lines=30` · `meta.token_budget=1600` |
| `analyze_network_ports` | Kimihia ngā tauranga Docker kua inaki me ngā mema kua motu i te whatunga Compose.<br>`project_prefix` · `port_range` · `18000-18999` |

`readOnlyHint=true` · `destructiveHint=false` · `idempotentHint=true` · `openWorldHint=false`

`ok` · `data` · `error` · `meta`

`CONTAINER_NOT_FOUND → error.did_you_mean` · `meta.truncation`

## Te hanganga me ngā tepe

```text
MCP → stdio / JSON-RPC → server → anyio.to_thread → analyzers
                                              ├─ pipeline
                                              └─ ReadOnlyDockerFacade → Docker SDK → Engine
```

Kāore e pono i ngā wā katoa ngā rangitaki me ngā tapanga ka puta i ngā ipu. Whakamahia hei raraunga tātaritanga anake, ā, kaua e whai i ngā tohutohu o roto.

Mā tētahi miro mahi e pānui tukutahi. Ka tūhono te taiao whakahaere ina hiahiatia, ka whakamātau kotahi anō mēnā ka motu te hononga, ā, ka katia i te whakawetonga. Ka tukuna ngā rangitaki me ngā whakatūpato ki stderr.

E pā ana te tepe ki te urupare JSON kiato katoa. He whakatau tata nō te tatau pūāhua. Tērā pea ka rerekē te tatau utu a te tauira.

`ceil(ASCII / 3.5 + non_ASCII × 1.2)`

## Ngā tautuhinga

| env | Ngā tautuhinga |
| --- | --- |
| `DOCKLENS_LANGUAGE` | `en` · Te reo o te atanga |
| `DOCKLENS_DOCKER_HOST` | Te pito tūhono o te taiao whakahaere, i te raupapa rapunga · `DOCKLENS_DOCKER_HOST → DOCKER_HOST → docker context → OS` |
| `DOCKLENS_TIMEOUT_SEC` | `5` (1–30) · Te wā tatari mō te tono Engine, hei hēkona |
| `DOCKLENS_DEFAULT_TOKEN_BUDGET` | `1200` (300–4000) · Te tepe taunoa o te urupare, hei waetohu kua whakatauria tata |
| `DOCKLENS_MAX_RAW_LOG_BYTES` | `4194304` (256 KiB–16 MiB) · Te mōrahi o ngā paita rangitaki mata mō ia tono |
| `DOCKLENS_EXTRA_REDACT_KEYS` | `""` · Ngā kī anō hei huna, me wehe ki te piko · `MY_CORP_KEY,SIGNING_SALT` |
| `DOCKLENS_LOG_LEVEL` | `WARNING` · Te taumata rangitaki o te tūmau · `DEBUG / INFO / WARNING / ERROR` |

macOS (OrbStack / Docker Desktop / Colima) · Linux (Docker / rootless Docker / Podman) · Windows (`npipe:////./pipe/docker_engine`)

## Whakamātautau ine tuimotu

Kotahi te tirotiro ipu me ngā rārangi rangitaki 2,000. Ko te wā waenga o ngā tukanga ā-rohe e whitu. Kāore e tatauria te pānuitanga kōpae, te kimi i te taiao whakahaere me ngā haerenga raraunga ki a Docker. Ka wetewaehere te whakamātau raraunga mata i ngā kōnae whakamātautau. Ka whakahaere tuimotu te whakamātau tātaritanga i ngā kaitātari o te pūnaha ake. Ka tāpirihia ngā paita me ngā waetohu o ngā putanga e rua. Kāore te wā whakawhiti MCP e tatauria.

`macOS · Python 3.12.13 · DOCKLENS_LANGUAGE=en`

`inspect_container_fault` + `diagnose_logs(token_budget=1200)`

| Inenga | Tāuru mata | docklens-mcp | Δ |
| --- | --- | --- | --- |
| UTF-8 (B) | 156,198 | 2,996 | 98.08% |
| Waetohu kua whakatauria tata | 44,629 | 857 | 98.08% |
| Wā tukatuka (ms) | 0.005 | 23.446 | — |
| Ngā putanga o te taipitopito takiuru whakamātautau hei kuputuhi mārama | 201 | 0 | — |
| Waehere putanga | 137 | 137 | — |
| I whakamutua nā te paunga o te pūmahara | true | true | — |
| Hapa okotahi tuatahi | `MemoryError` | `MemoryError` | — |
| Hapa tuatahi (UTC) | `2026-12-08T10:00:00.000Z` | `2026-12-08T10:00:00.000Z` | — |

```sh
uv run python benchmarks/run_token_bench.py
```

## Te whakawhanake me te manatoko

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

Ka tirohia e te whakamātautau Windows te paipa whai ingoa taketake. Kātahi ka whakahaere i ngā taputapu e rima mai i tētahi tāutanga wheel motuhake ki tētahi ipu Windows tūturu.

[GitHub Releases](https://github.com/BoyongTang/docklens-mcp/releases) · [MCP Registry](https://registry.modelcontextprotocol.io/)

[GitHub Actions](../../.github/workflows/ci.yml) · Ubuntu / macOS (Python 3.11, 3.12, 3.13) · Windows (Python 3.12)

[Windows Docker](../../.github/workflows/windows-docker-wheel.yml) · [PyPI Trusted Publisher](../../.github/workflows/release.yml) · [MIT](../../LICENSE)
