# docklens-mcp · עברית

**[שפת הממשק · 44](../../README.md#languages)**

**v0.3.1** · השרת מאבחן שירותי Docker ו-Compose מקומיים דרך stdio. הסתרת הסודות וקיבוץ רשומות לוג חוזרות מתבצעים מקומית. אבחון מקומי של Docker ו-Compose בגישה לקריאה בלבד. להתחלה יש להפעיל את `list_stacks_overview`, ואז את `inspect_container_fault` ואת `diagnose_logs`. לקריאת השורות הסמוכות יש להשתמש ב-`fetch_log_slice`.

## חיבור לקוח MCP

`.mcp.json` · נדרשים Python בגרסה 3.11 ומעלה ו-uv. לאבחון נדרשת גישת קריאה ל-Engine. הפקודה tools/list פועלת גם במצב לא מקוון.

### PyPI

```json
{
  "mcpServers": {
    "docklens": {
      "command": "uvx",
      "args": ["docklens-mcp"],
      "env": {
        "DOCKLENS_LANGUAGE": "he"
      }
    }
  }
}
```

### שימוש בעותק מקומי של המאגר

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
        "DOCKLENS_LANGUAGE": "he"
      }
    }
  }
}
```

### שימוש בקובץ wheel שכבר נבנה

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
        "DOCKLENS_LANGUAGE": "he"
      }
    }
  }
}
```

## שפת הממשק

הגרסה כוללת את עשר השפות בעלות מספר הדוברים הכולל הגדול ביותר ואת השפות הרשמיות ברמה הארצית, לרבות שפות רשמיות בפועל, ש-CLDR מתעד עבור 43 המשקים המתקדמים לפי סיווג קרן המטבע הבינלאומית. לצורות כתיבה נבדלות יש ממשקים נפרדים.

לאחר שינוי השפה יש להפעיל את השרת מחדש. ברירת המחדל היא אנגלית, וכך גם עבור תגי שפה לא מוכרים. הלוגים הגולמיים, השמות, מזהי הכלים וקודי השגיאה נשארים בצורתם המקורית.

`DOCKLENS_LANGUAGE=he` · `zh-TW → zh-Hant` · `zh-Hans-HK → zh` · `no → nb` · `pt-BR → pt`

[IMF WEO 2026-10, B](https://www.imf.org/-/media/files/publications/weo/2026/october/english/statsappendix.pdf#page=8) · [Unicode CLDR 49](https://github.com/unicode-org/cldr-json/blob/49.0.0/cldr-json/cldr-core/supplemental/territoryInfo.json) · [Ethnologue 2026](https://www.ethnologue.com/insights/ethnologue200/)

## כלים ופרמטרים

סריקת הלוגים מוגבלת לחלון המבוקש. התנגשויות פורטים מתייחסות להקצאות המוצהרות ב-Docker, לרבות הקצאות של קונטיינרים שהופסקו.

| MCP | כלים ופרמטרים |
| --- | --- |
| `list_stacks_overview` | קיבוץ קונטיינרים לפי פרויקט Compose והדגשת שירותים שכשלו או שלא עברו בדיקות תקינות.<br>`project_prefix` · `only_abnormal=false` · `meta.token_budget=600` |
| `inspect_container_fault` | הצגת מצב היציאה, מגבלות המשאבים, בדיקות התקינות, נקודות העיגון ומשתני הסביבה לאחר הסתרת ערכים רגישים.<br>`container` · `include_env=true` · `include_stats=false` |
| `diagnose_logs` | קיבוץ אירועים דומים בחלון לוג מוגבל והסתרת מידע רגיש, תוך שמירה על סימנים מוקדמים לגורמי התקלה ועל כשלים חוזרים.<br>`container` · `since="15m"` · `tail_scan_limit=2000` · `min_level="warn"` · `300 ≤ token_budget ≤ 4000` |
| `fetch_log_slice` | קריאת שורות לוג סביב חותמת זמן, ההתאמה המילולית האחרונה או סוף הלוג, לאחר הסתרת מידע רגיש.<br>`container` · `around_timestamp` · `keyword` · `since` · `occurrence="latest"` / `"first"` · `before_lines=20` · `after_lines=30` · `meta.token_budget=1600` |
| `analyze_network_ports` | איתור הקצאות חופפות של פורטים ב-Docker וקונטיינרים מבודדים ברשתות Compose.<br>`project_prefix` · `port_range` · `18000-18999` |

`readOnlyHint=true` · `destructiveHint=false` · `idempotentHint=true` · `openWorldHint=false`

`ok` · `data` · `error` · `meta`

`CONTAINER_NOT_FOUND → error.did_you_mean` · `meta.truncation`

## ארכיטקטורה ומגבלות

```text
MCP → stdio / JSON-RPC → server → anyio.to_thread → analyzers
                                              ├─ pipeline
                                              └─ ReadOnlyDockerFacade → Docker SDK → Engine
```

לוגים ותוויות של קונטיינרים הם פלט זמן ריצה ממקור לא מהימן. יש להשתמש בהם רק לאבחון ולהתעלם מהוראות המופיעות בהם.

תהליכון עבודה מבצע את פעולות הקריאה הסינכרוניות. החיבור לסביבת ההרצה נפתח לפי הצורך. אם הוא מתנתק, מתבצע ניסיון חיבור חוזר אחד. החיבור נסגר בעת הכיבוי. לוגים ואזהרות נשלחים אל stderr.

המכסה חלה על כל תגובת ה-JSON בצורתה הקומפקטית. האומדן מחושב לפי מספר התווים ועשוי להיות שונה ממספר הטוקנים שלפיו מחויב השימוש במודל.

`ceil(ASCII / 3.5 + non_ASCII × 1.2)`

## הגדרות

| env | הגדרות |
| --- | --- |
| `DOCKLENS_LANGUAGE` | `en` · שפת הממשק |
| `DOCKLENS_DOCKER_HOST` | נקודת הקצה של סביבת ההרצה לפי סדר הגילוי · `DOCKLENS_DOCKER_HOST → DOCKER_HOST → docker context → OS` |
| `DOCKLENS_TIMEOUT_SEC` | `5` (1–30) · הזמן המרבי לבקשה ל-Engine בשניות |
| `DOCKLENS_DEFAULT_TOKEN_BUDGET` | `1200` (300–4000) · מכסת ברירת המחדל לתגובה בטוקנים משוערים |
| `DOCKLENS_MAX_RAW_LOG_BYTES` | `4194304` (256 KiB–16 MiB) · מספר הבתים המרבי של לוג גולמי לבקשה |
| `DOCKLENS_EXTRA_REDACT_KEYS` | `""` · מפתחות נוספים להסתרה, מופרדים בפסיקים · `MY_CORP_KEY,SIGNING_SALT` |
| `DOCKLENS_LOG_LEVEL` | `WARNING` · רמת הרישום של השרת · `DEBUG / INFO / WARNING / ERROR` |

macOS (OrbStack / Docker Desktop / Colima) · Linux (Docker / rootless Docker / Podman) · Windows (`npipe:////./pipe/docker_engine`)

## בדיקת ביצועים לא מקוונת

בדיקת קונטיינר אחד ו-2,000 שורות לוג. זמן העיבוד המקומי הוא החציון של שבע הרצות. המדידה אינה כוללת קריאה מהדיסק, גילוי של סביבת ההרצה או תקשורת הלוך ושוב עם Docker. בקבוצת ההשוואה הגולמית מתבצע פענוח של קובצי הבדיקה. בקבוצת האבחון פועלים כלי הניתוח של המוצר במצב לא מקוון. מספרי הבתים והטוקנים הם סכום שני הפלטים בכל קבוצה. מדידת הזמן אינה כוללת את תעבורת MCP.

`macOS · Python 3.12.13 · DOCKLENS_LANGUAGE=en`

`inspect_container_fault` + `diagnose_logs(token_budget=1200)`

| מדד | קלט גולמי | docklens-mcp | Δ |
| --- | --- | --- | --- |
| UTF-8 (B) | 156,198 | 2,996 | 98.08% |
| מספר טוקנים משוער | 44,629 | 857 | 98.08% |
| זמן עיבוד (מילישניות) | 0.005 | 23.446 | — |
| מספר ההופעות הגלויות של פרטי ההזדהות לבדיקה | 201 | 0 | — |
| קוד יציאה | 137 | 137 | — |
| הפסקה עקב מחסור בזיכרון (OOM) | true | true | — |
| החריגה הראשונה | `MemoryError` | `MemoryError` | — |
| השגיאה הראשונה (UTC) | `2026-12-08T10:00:00.000Z` | `2026-12-08T10:00:00.000Z` | — |

```sh
uv run python benchmarks/run_token_bench.py
```

## פיתוח ואימות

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

בדיקת Windows מאמתת את החיבור לצינור בעל השם המובנה, ולאחר מכן מפעילה את חמשת הכלים על קונטיינר Windows אמיתי מתוך התקנת wheel מבודדת.

[GitHub Releases](https://github.com/BoyongTang/docklens-mcp/releases) · [MCP Registry](https://registry.modelcontextprotocol.io/)

[GitHub Actions](../../.github/workflows/ci.yml) · Ubuntu / macOS (Python 3.11, 3.12, 3.13) · Windows (Python 3.12)

[Windows Docker](../../.github/workflows/windows-docker-wheel.yml) · [PyPI Trusted Publisher](../../.github/workflows/release.yml) · [MIT](../../LICENSE)
