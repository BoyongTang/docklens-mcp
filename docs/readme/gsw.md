# docklens-mcp · Schwiizerdütsch

**[Spraach vo de Bedienoberflächi · 44](../../README.md#languages)**

**v0.3.1** · De Server prüeft lokali Docker- und Compose-Dienscht über stdio. Er verdeckt Gheimnis und fasst widerholti Log-Iiträg lokal zäme. Lokali Diagnose für Docker und Compose mit reine Lesezuegriff. Fang mit `list_stacks_overview` aa und nimm dänn `inspect_container_fault` und `diagnose_logs`. Mit `fetch_log_slice` gsehsch d Logziile rund um en Träffer.

## En MCP-Client aaschlüüsse

`.mcp.json` · Du bruuchsch Python 3.11+ und uv. Für d Diagnose bruuchsch Lesezuegriff uf d Docker Engine. tools/list funktioniert au ohni Verbindig zur Engine.

### PyPI

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": ["docklens-mcp"],
      "env": {
        "DOCKLENS_LANGUAGE": "gsw"
      }
    }
  }
}
```

### E lokali Kopie vom Code bruuche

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
        "DOCKLENS_LANGUAGE": "gsw"
      }
    }
  }
}
```

### E fertigi Wheel-Datei bruuche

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
        "DOCKLENS_LANGUAGE": "gsw"
      }
    }
  }
}
```

## Spraach vo de Bedienoberflächi

Die Version unterstützt die zäh Sprache mit de meischte Sprecherinne und Sprecher und die Sprache, wo d CLDR für die 43 fortgschrittene Volkswirtschafte vom IWF landeswiit als offiziell oder faktisch offiziell uffüert. Für verschideni Schriftforme git’s eigeti Oberfläche.

Start de Server nach em Spraachwächsel neu. Änglisch isch voreigstellt und wird au für unbekannti Spraachkennige bruucht. Rohlogs, Näme, Tool-IDs und Fählercodes blibed unveränderet.

`DOCKLENS_LANGUAGE=gsw` · `zh-TW → zh-Hant` · `zh-Hans-HK → zh` · `no → nb` · `pt-BR → pt`

[IMF WEO 2026-10, B](https://www.imf.org/-/media/files/publications/weo/2026/october/english/statsappendix.pdf#page=8) · [Unicode CLDR 49](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/territoryInfo.json) · [Ethnologue 2026](https://www.ethnologue.com/insights/ethnologue200/)

## Wärchzüüg und Parameter

D Logs werded im gwünschte Bereich dursuecht. Port-Konflikt beträffed d Port-Bindige, wo im Docker deklariert sind, au die vo gschtoppte Container.

| MCP | Wärchzüüg und Parameter |
| --- | --- |
| `list_stacks_overview` | Gruppier d Container nach Compose-Projekt und heb Dienscht hervor, wo abgstürzt sind oder de Gsundheitscheck nöd bestönd.<br>`project_prefix` · `only_abnormal=false` · `meta.token_budget=600` |
| `inspect_container_fault` | Zeig, wie de Container beendet worde isch, weli Ressourcegränze, Gsundheitschecks und Mounts er hät und wie d Umgäbigsvariable mit verdeckte sensible Wärt usgsehnd.<br>`container` · `include_env=true` · `include_stats=false` |
| `diagnose_logs` | Fass ähnligi Fähler in eme begrenzte Logusschnitt zäme und deck sensibli Aagabe ab. Bhalt die erschte Hiwiis uf d Ursach und die häufigschte Fähler.<br>`container` · `since="15m"` · `tail_scan_limit=2000` · `min_level="warn"` · `300 ≤ token_budget ≤ 4000` |
| `fetch_log_slice` | Lies Logziile mit verdeckte sensible Aagabe rund um en Ziitstämple oder de letscht wortwörtlich Träffer, oder lies s Ändi vom Log.<br>`container` · `around_timestamp` · `keyword` · `since` · `occurrence="latest"` / `"first"` · `before_lines=20` · `after_lines=30` · `meta.token_budget=1600` |
| `analyze_network_ports` | Find Docker-Portbindige, wo sich überschniided, und isolierti Container i Compose-Netzwärk.<br>`project_prefix` · `port_range` · `18000-18999` |

`readOnlyHint=true` · `destructiveHint=false` · `idempotentHint=true` · `openWorldHint=false`

`ok` · `data` · `error` · `meta`

`CONTAINER_NOT_FOUND → error.did_you_mean` · `meta.truncation`

## Ufbau und Gränze

```text
MCP → stdio / JSON-RPC → server → anyio.to_thread → analyzers
                                              ├─ pipeline
                                              └─ ReadOnlyDockerFacade → Docker SDK → Engine
```

Containerlogs und Labels sind nöd vertrauenswürdigi Laufziitdate. Bruch si nume für d Diagnose und nie als Aawiisige.

En Worker-Thread erledigt die synchrone Läsezuegriff. D Verbindig zur Laufziitumgäbig wird erscht ufbaut, wänn s si bruucht. Wänn si abbricht, probiert de Server s eimal nomal. Bim Abstelle macht er d Verbindig zue. Logs und Warnige gönd uf stderr.

S Budget gilt für die ganzi kompakti JSON-Antwort. D Schätzig basiert uf de Aazahl Zeiche. D Aazahl Token, wo s Modell verrechnet, cha devo abwiiche.

`ceil(ASCII / 3.5 + non_ASCII × 1.2)`

## Iistellige

| env | Iistellige |
| --- | --- |
| `DOCKLENS_LANGUAGE` | `en` · Spraach vo de Bedienoberflächi |
| `DOCKLENS_DOCKER_HOST` | Endpunkt vo de Laufziitumgäbig i de Suechreiefolg · `DOCKLENS_DOCKER_HOST → DOCKER_HOST → docker context → OS` |
| `DOCKLENS_TIMEOUT_SEC` | `5` (1–30) · Ziitlimit für Engine-Aafraage i Sekunde |
| `DOCKLENS_DEFAULT_TOKEN_BUDGET` | `1200` (300–4000) · Standardbudget pro Antwort i gschätzte Token |
| `DOCKLENS_MAX_RAW_LOG_BYTES` | `4194304` (256 KiB–16 MiB) · Maximali Aazahl rohe Log-Bytes pro Aafraag |
| `DOCKLENS_EXTRA_REDACT_KEYS` | `""` · Zuesätzlechi Schlüssel, wo mer d Wärt söll verdecke, mit Komma trennt · `MY_CORP_KEY,SIGNING_SALT` |
| `DOCKLENS_LOG_LEVEL` | `WARNING` · Logstufe vom Server · `DEBUG / INFO / WARNING / ERROR` |

macOS (OrbStack / Docker Desktop / Colima) · Linux (Docker / rootless Docker / Podman) · Windows (`npipe:////./pipe/docker_engine`)

## D Leischtig ohni Netz mässe

E Container-Inspektion und 2000 Logziile. D lokali Verarbeitigsziit isch de Median us sibe Durchläuf. S Läse ab de Platte, d Suechi nach de Laufziitumgäbig und d Kommunikation mit Docker zelled nöd mit. Bi de Rohdatemässig werded d Teschtdateie dekodiert. Bi de Diagnosemässig laufed die gliiche Analysefunktione wie im Betrieb, aber offline. Bytes und Tokens werded über beidi Uusgabe zämezellt. D Ziitmässig schlüüsst de MCP-Transport us.

`macOS · Python 3.12.13 · DOCKLENS_LANGUAGE=en`

`inspect_container_fault` + `diagnose_logs(token_budget=1200)`

| Mässgrössi | Rohi Iigaabe | docklens-mcp | Δ |
| --- | --- | --- | --- |
| UTF-8 (B) | 156,198 | 2,996 | 98.08% |
| Gschätzti Token | 44,629 | 857 | 98.08% |
| Verarbeitigsziit (ms) | 0.005 | 23.446 | — |
| Aazahl Fundstellene vo de Test-Zuegangsdate im Klartext | 201 | 0 | — |
| Exitcode | 137 | 137 | — |
| Wäge Speichermangel beendet | true | true | — |
| Erschti Exception | `MemoryError` | `MemoryError` | — |
| Erschte Fähler (UTC) | `2026-12-08T10:00:00.000Z` | `2026-12-08T10:00:00.000Z` | — |

```sh
uv run python benchmarks/run_token_bench.py
```

## Entwicklig und Überprüefig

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

De Windows-Test prüeft zerscht d Verbindig über d iibaute Named Pipe vo Windows. Dänn probiert er die füf Wärchzüüg us ere isolierte Wheel-Installation a mene echte Windows-Container uus.

[GitHub Releases](https://github.com/BoyongTang/docklens-mcp/releases) · [MCP Registry](https://registry.modelcontextprotocol.io/)

[GitHub Actions](../../.github/workflows/ci.yml) · Ubuntu / macOS (Python 3.11, 3.12, 3.13) · Windows (Python 3.12)

[Windows Docker](../../.github/workflows/windows-docker-wheel.yml) · [PyPI Trusted Publisher](../../.github/workflows/release.yml) · [MIT](../../LICENSE)
