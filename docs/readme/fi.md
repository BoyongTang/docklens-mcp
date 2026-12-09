# docklens-mcp · Suomi

**[Käyttöliittymän kieli · 44](../../README.md#languages)**

**v0.3.0** · Palvelin tutkii paikallisia Docker- ja Compose-palveluita stdio-yhteyden kautta. Se peittää salaisuudet ja ryhmittelee toistuvat lokimerkinnät paikallisesti. Paikallinen Docker- ja Compose-diagnostiikka vain lukuun. Aloita työkalulla `list_stacks_overview` ja käytä sitten työkaluja `inspect_container_fault` ja `diagnose_logs`. Työkalu `fetch_log_slice` näyttää ympäröivät lokirivit.

## MCP-asiakkaan yhdistäminen

`.mcp.json` · Edellyttää Python 3.11+:aa ja uv-ohjelmaa. Diagnostiikka edellyttää Docker Enginen lukuoikeutta. tools/list toimii myös ilman yhteyttä Engineen.

### PyPI

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": ["docklens-mcp"],
      "env": {
        "DOCKLENS_LANGUAGE": "fi"
      }
    }
  }
}
```

### Paikallisen lähdekoodikopion käyttö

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
        "DOCKLENS_LANGUAGE": "fi"
      }
    }
  }
}
```

### Valmiin wheel-paketin käyttö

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
        "DOCKLENS_LANGUAGE": "fi"
      }
    }
  }
}
```

## Käyttöliittymän kieli

Tämä julkaisu kattaa puhujien kokonaismäärän perusteella kymmenen yleisintä kieltä sekä kielet, jotka CLDR luokittelee valtakunnallisesti virallisiksi tai käytännössä virallisiksi IMF:n 43 kehittyneessä taloudessa. Eri kirjoitusmuodoille on omat käyttöliittymänsä.

Käynnistä palvelin uudelleen kielenvaihdon jälkeen. Englanti on oletuskieli, jota käytetään myös tuntemattomille kielitunnisteille. Raakalokit, nimet, työkalutunnisteet ja virhekoodit säilyvät alkuperäisessä muodossaan.

`DOCKLENS_LANGUAGE=fi` · `zh-TW → zh-Hant` · `zh-Hans-HK → zh` · `no → nb` · `pt-BR → pt`

[IMF WEO 2026-10, B](https://www.imf.org/-/media/files/publications/weo/2026/october/english/statsappendix.pdf#page=8) · [Unicode CLDR 49](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/territoryInfo.json) · [Ethnologue 2026](https://www.ethnologue.com/insights/ethnologue200/)

## Työkalut ja parametrit

Lokeja tutkitaan pyydetyltä väliltä. Porttiristiriidat koskevat Dockerissa määritettyjä porttisidontoja, myös pysäytettyjen säiliöiden sidontoja.

| MCP | Työkalut ja parametrit |
| --- | --- |
| `list_stacks_overview` | Ryhmittele kontit Compose-projektin mukaan ja korosta virheeseen päättyneet palvelut sekä palvelut, joiden toimintakuntotarkistus epäonnistui.<br>`project_prefix` · `only_abnormal=false` · `meta.token_budget=600` |
| `inspect_container_fault` | Selitä päättymistila, resurssirajat, toimintakuntotarkistukset ja liitokset. Näytä ympäristömuuttujat arkaluonteiset arvot peitettyinä.<br>`container` · `include_env=true` · `include_stats=false` |
| `diagnose_logs` | Ryhmittele rajatun lokiotteen virheet ja peitä arkaluonteiset tiedot. Säilytä ensimmäiset vihjeet syystä sekä usein toistuvat virheet.<br>`container` · `since="15m"` · `tail_scan_limit=2000` · `min_level="warn"` · `300 ≤ token_budget ≤ 4000` |
| `fetch_log_slice` | Lue lokirivejä aikaleiman tai viimeisimmän tarkan tekstihaun osuman ympäriltä tai lokin lopusta. Arkaluonteiset tiedot peitetään.<br>`container` · `around_timestamp` · `keyword` · `since` · `occurrence="latest"` / `"first"` · `before_lines=20` · `after_lines=30` · `meta.token_budget=1600` |
| `analyze_network_ports` | Etsi päällekkäiset Docker-porttimääritykset ja muista eristyneet Compose-verkon kontit.<br>`project_prefix` · `port_range` · `18000-18999` |

`readOnlyHint=true` · `destructiveHint=false` · `idempotentHint=true` · `openWorldHint=false`

`ok` · `data` · `error` · `meta`

`CONTAINER_NOT_FOUND → error.did_you_mean` · `meta.truncation`

## Arkkitehtuuri ja rajoitukset

```text
MCP → stdio / JSON-RPC → server → anyio.to_thread → analyzers
                                              ├─ pipeline
                                              └─ ReadOnlyDockerFacade → Docker SDK → Engine
```

Konttien lokit ja tunnisteet ovat epäluotettavaa ajonaikaista tulostetta. Käsittele niitä vain diagnostiikkatietoina, älä ohjeina.

Työsäie suorittaa synkroniset lukutoiminnot. Yhteys ajoympäristöön avataan tarvittaessa. Jos yhteys katkeaa, palvelin yrittää muodostaa sen kerran uudelleen. Yhteys suljetaan palvelimen sammuessa. Lokit ja varoitukset kirjoitetaan stderr-virtaan.

Budjetti koskee koko tiiviissä JSON-muodossa olevaa vastausta. Arvio perustuu merkkimääriin, joten mallin laskuttama tokenmäärä voi olla erilainen.

`ceil(ASCII / 3.5 + non_ASCII × 1.2)`

## Asetukset

| env | Asetukset |
| --- | --- |
| `DOCKLENS_LANGUAGE` | `en` · Käyttöliittymän kieli |
| `DOCKLENS_DOCKER_HOST` | Ajoympäristön yhteysosoite hakujärjestyksessä · `DOCKLENS_DOCKER_HOST → DOCKER_HOST → docker context → OS` |
| `DOCKLENS_TIMEOUT_SEC` | `5` (1–30) · Engine-pyynnön aikakatkaisu sekunteina |
| `DOCKLENS_DEFAULT_TOKEN_BUDGET` | `1200` (300–4000) · Vastauksen oletusbudjetti arvioituina tokeneina |
| `DOCKLENS_MAX_RAW_LOG_BYTES` | `4194304` (256 KiB–16 MiB) · Raakalokin enimmäiskoko tavuina pyyntöä kohden |
| `DOCKLENS_EXTRA_REDACT_KEYS` | `""` · Muut avaimet, joiden arvot peitetään, pilkuilla erotettuina · `MY_CORP_KEY,SIGNING_SALT` |
| `DOCKLENS_LOG_LEVEL` | `WARNING` · Palvelimen lokitaso · `DEBUG / INFO / WARNING / ERROR` |

macOS (OrbStack / Docker Desktop / Colima) · Linux (Docker / rootless Docker / Podman) · Windows (`npipe:////./pipe/docker_engine`)

## Suorituskykymittaus ilman verkkoyhteyttä

Yhden kontin tarkastus ja 2 000 lokiriviä. Paikallinen käsittelyaika on seitsemän ajon mediaani. Mukana eivät ole levyn lukeminen, ajoympäristön etsintä eivätkä Docker-pyyntöjen edestakaiset viiveet. Raakadatamittaus purkaa testitiedostot tekstiksi. Diagnostiikkamittaus ajaa tuotantokäytössä olevat analyysitoiminnot paikallisesti ilman verkkoyhteyttä. Tavujen ja tokenien määrät summataan kahdesta tulosteesta. Ajanotto ei sisällä MCP-tiedonsiirtoa.

`macOS · Python 3.12.13 · DOCKLENS_LANGUAGE=en`

`inspect_container_fault` + `diagnose_logs(token_budget=1200)`

| Mittari | Raakasyöte | docklens-mcp | Δ |
| --- | --- | --- | --- |
| UTF-8 (B) | 156,198 | 2,996 | 98.08% |
| Arvioitu tokenmäärä | 44,629 | 857 | 98.08% |
| Käsittelyaika (ms) | 0.005 | 23.446 | — |
| Selväkielisen testitunnisteen esiintymät | 201 | 0 | — |
| Paluukoodi | 137 | 137 | — |
| Lopetettu muistin loppumisen vuoksi | true | true | — |
| Ensimmäinen poikkeus | `MemoryError` | `MemoryError` | — |
| Ensimmäinen virhe (UTC) | `2026-12-08T10:00:00.000Z` | `2026-12-08T10:00:00.000Z` | — |

```sh
uv run python benchmarks/run_token_bench.py
```

## Kehitys ja varmennus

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

Windows-testi tarkistaa ensin yhteyden Windowsin oman nimetyn putken kautta. Sitten se testaa kaikki viisi työkalua eristetystä wheel-asennuksesta oikeaa Windows-konttia vasten.

[GitHub Releases](https://github.com/BoyongTang/docklens-mcp/releases) · [MCP Registry](https://registry.modelcontextprotocol.io/)

[GitHub Actions](../../.github/workflows/ci.yml) · Ubuntu / macOS (Python 3.11, 3.12, 3.13) · Windows (Python 3.12)

[Windows Docker](../../.github/workflows/windows-docker-wheel.yml) · [PyPI Trusted Publisher](../../.github/workflows/release.yml) · [MIT](../../LICENSE)
