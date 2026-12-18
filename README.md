# Conduit

Conduit is a Python toolkit for finding economic time series, checking what
they measure, and keeping a local history in DuckDB. A saved definition
includes the provider request, the evidence behind its classification and
the information needed to refresh it later.

The [MIT license](LICENSE) covers the code. Bring your own credentials
and build your own registry. No populated database or provider downloads
are included. Check each provider’s terms before sharing data or snapshots.

| I want to… | Start here |
| --- | --- |
| Check or migrate stored labels | [Metadata harmonization](#metadata-harmonization) |
| Give clients a read-only database copy | [Deploy a snapshot](#deploy-a-snapshot) |
| Map concepts to coverage categories | [Lookup and CSV export](COVERAGE.md#map-concepts-to-categories) |
| Compare coverage across economies | [Rebuild the dashboard](#coverage-dashboard) and [scoring guide](COVERAGE.md) |
| Try the storage API without credentials | [Offline quickstart](#offline-quickstart) |
| Find sovereign yields, bill auctions or central bank rates | [Bond and rate catalogs](PROVIDERS.md#bond-and-rate-catalogs) |
| Search saved general series | [Local search](PROVIDERS.md#search-and-retrieve-saved-series) |
| Choose a source and download a series | [Provider index](#provider-index) and [live examples](PROVIDERS.md) |
| Refresh after a new release | [Update saved observations](#refresh-after-a-new-release) |
| Register or correct a series | [CPI walkthrough](SERIES_WORKFLOW.md) |
| Review gaps in saved metadata | [Review and apply proposals](SERIES_WORKFLOW.md#review-missing-metadata) |
| Change a connector | [Code map](#code-map) and [agent guide](AGENTS.md) |

## Setup

Run from the repository root with [uv](https://docs.astral.sh/uv/) and Python
3.12 (the pinned version). Use a Unix environment such as macOS or Linux.
The vocabulary module imports `fcntl`.

```sh
git clone https://github.com/jesseanakkuri/conduit-public.git
cd conduit-public
uv sync --locked
mkdir -p data
uv run python -m unittest discover -s tests
```

Use `uv run python` for the examples. Most work uses Python imports.
The metadata review command is available through
`uv run python -m src.metadata_review --help`.

For live access set the relevant variable in the environment or a project-root
`.env` file. Copy `.env.example` to `.env` and fill in only the keys you need.
Keep credentials out of version control.

| Source | Variable |
| --- | --- |
| FRED | `FRED_API_KEY` |
| Destatis GENESIS | `DESTATIS_API_TOKEN` |
| Stats NZ Aotearoa Data Explorer | `STATS_NZ_API_KEY` |

For optional authenticated BLS requests, export `BLS_API_KEY` in your shell.

## Coverage dashboard

After setup, run this from the project root with a populated registry.

```sh
.venv/bin/python -m src.coverage_dashboard
```

Open `output/coverage/Coverage.html` in a browser. Bookmark
that file or double-click it in Finder. Rerun the command after updating
the registry, then reload an open tab. Each run reads all three local
catalogs, recalculates scores and replaces the same HTML and three CSVs.
The page works offline. The command leaves the database untouched.

For CSVs alone, run `.venv/bin/python -m src.coverage_report`.
See [Coverage reporting](COVERAGE.md) for cutoffs, output paths, score
weights and adding concepts.

## Offline quickstart

Paste this into Python. It stores two synthetic observations and reads the
summary. Closing the connection discards the example.

```python
from src.connection.series import normalize_download
from src.database import open_registry, register, store_download

params = {"agency": "fred", "series_id": "DEMO"}
metadata = {
    "series_id": "DEMO",
    "name_from_provider": "Synthetic monthly example",
    "identifier_to_api": params,
    "evidence": {"source": "invented for this example"},
}
result = normalize_download("fred", {"series_id": "DEMO"}, rows=[("2025-02", None), ("2025-01", 12)])
with open_registry(":memory:") as db:
    sid = register(db, metadata, descriptors={"frequency": "monthly"})
    record = store_download(db, sid, result)
    print(sid, record["last_date"], record["last_value"])
    # fred:DEMO 2025-01-01 12.0
```

February is stored with a null value. The summary points to January because
it holds the latest non-null value. Dates label reporting periods. Check the
connector's date convention, units, scale and adjustment before comparing series.

## From a search to a saved series

This workflow covers the general series registry. For bonds and interest rates, start with the [catalog examples](PROVIDERS.md#bond-and-rate-catalogs).

1. **Select** a live candidate with `discover(agency, query, members=...)`.
   A query can be a search phrase, table ID, flow reference or recipe key.
   Inspect titles and dimensions before choosing. Use a limit from 1 to 100.
2. **Inspect** the full request with `get_metadata(**hit["parameters"])`.
   Check the evidence and resolve descriptors against the controlled vocabulary.
3. **Register** the definition with `register(db, metadata, ...)`. Keep the
   returned ID, for example `fred:CPIAUCSL`. An existing ID retains its definition.
4. **Populate** the history with `refresh(db, sid)`. If you have already called
   `download(**hit["parameters"])`, use `store_download(db, sid, result)` instead.

Local search works without network access. Its hits contain
`{"series_id": "fred:CPIAUCSL"}` for the local getters. Live calls need
the provider request, available on a saved record as `identifier_to_api`.
Local `members` filter harmonized descriptors. Live `members` select provider dimensions.

## Refresh after a new release

After the provider publishes new data, run this from the repository root.
Replace `fred:CPIAUCSL` with the exact ID returned by `register()`. You can
[look up a saved ID](PROVIDERS.md#search-and-retrieve-saved-series) if needed.
Keep the provider credentials available. This command writes to
`data/metadata.duckdb`.

```sh
uv run python - <<'PYTHON'
from src.database import get_record, open_registry, refresh

sid = "fred:CPIAUCSL"
with open_registry() as db:
    before = get_record(db, sid)
    after = refresh(db, sid)
    print("Before", before["last_date"], before["last_value"])
    print("After ", after["last_date"], after["last_value"])
    print("Downloaded", after["last_downloaded"])
PYTHON
```

Conduit reuses the saved provider request. You can skip discovery, metadata
retrieval and registration. The [refresh transaction](SERIES_WORKFLOW.md#4-download-retrieves-observations-and-refresh-saves-them)
adds new dates, replaces values for returned dates and keeps dates omitted
from the response. It leaves the saved definition and descriptors in place.

Check `last_date` against the expected observation period. It identifies the
latest non-null value. A newer `last_downloaded` alone can mean the provider
revised earlier periods or has yet to publish the next observation.

Run this on demand or from your own scheduled job. Registration alone
doesn't schedule updates. For [bonds and interest rates](PROVIDERS.md#bond-and-rate-catalogs),
use `src.bonds.refresh(db, sid)` or `src.interest_rates.refresh(db, sid)`
with the ID from that catalog.

## Provider index

For the [Phase 2 publisher comparison](PROVIDERS.md#phase-2-publisher-comparison), see New York Fed, Census, World Bank, IMF and OECD.

For direct US releases use [BEA, BLS and the Federal Reserve](PROVIDERS.md#direct-us-publishers).
The Phase 1 comparison build is separate from the research registry and live snapshots.

For policy rates, overnight benchmarks, compounded averages and indices, see [interest rates](PROVIDERS.md#interest-rates).

For government debt use the separate [sovereign bond catalog and refresh API](PROVIDERS.md#sovereign-bond-yields).

These are the literal keys accepted by the [dispatcher](src/connection/series.py).
The [provider reference](PROVIDERS.md) covers selection details, release
shortcuts and limits on available history.

| Coverage | Agency keys |
| --- | --- |
| International | [`bis`, `imf`, `oecd`](PROVIDERS.md#bis-imf-and-oecd), [`ecb`](PROVIDERS.md#european-central-bank), [`eurostat`](PROVIDERS.md#eurostat) |
| US, Canada, UK | [`fred`, `statcan`, `ons`](PROVIDERS.md#discover-and-download-a-series) |
| Asia and Pacific | `abs`, `censtatd`, `estat`, `japan_cabinet`, `singstat`, `stats_nz` |
| Nordic countries | `scb`, `ssb`, `statbank_dk`, `statfin` |
| Other European sources | `cbs_nl`, `cso_ie`, `destatis`, `ine_es`, `ine_pt`, `insee_fr`, `istat_it`, `nbb_be`, `seco`, `statbel_be`, `statistik_at`, `swiss_fso` |
| Calculated series | [`derived_accounts`](PROVIDERS.md#other-national-accounts-calculations), [`eurostat_derived`](PROVIDERS.md#derived-eurostat-volumes) |

Calculated series can fetch multiple remote inputs. Check the recipe and
vintage before treating an estimate as comparable to a published aggregate.

## Code map

| Location | Responsibility |
| --- | --- |
| [bonds.py](src/bonds.py) | Sovereign curve and bill definitions, storage and refresh via [yield feeds](src/connection/bonds.py) and [auction reports](src/connection/bond_auctions.py) |
| [interest_rates.py](src/interest_rates.py) | Policy rates, overnight benchmarks and compounded series via [rate feeds](src/connection/interest_rates.py) and [BOJ handling](src/connection/japan_boj.py) |
| [series.py](src/connection/series.py) | Routes discovery and downloads, normalizes dates and values, re-exports `get_metadata` |
| [metadata.py](src/connection/metadata.py) | Builds provider identities, descriptors and evidence |
| [Connector modules](src/connection/) | Catalogue queries, APIs, release parsing and calculations. Shared helpers include `sdmx.py` and `pxweb.py` |
| [config/](config/) | URL and path constants plus the [controlled vocabulary](config/harmonization.py) |
| [database.py](src/database.py) | Schema, migration, registration, descriptor edits and observation transactions |
| [local_series.py](src/local_series.py) | Ranked local search and saved metadata and observation retrieval |
| [metadata_review.py](src/metadata_review.py) | Exports missing fields for review and applies reviewed proposals |
| [coverage_report.py](src/coverage_report.py) | Read-only aggregation, [concept classification](config/coverage_categories.json), scoring and CSV output |
| [coverage_dashboard.py](src/coverage_dashboard.py) | Runs the report and embeds the results in the [HTML template](src/coverage_template.html) |
| [tests/](tests/) | Connector fixtures, parsing checks and in-memory registry examples |

## Metadata harmonization

All three catalogs use [one controlled vocabulary](config/harmonization.py).
Use canonical names such as `Canada` in SQL. Compact codes such as `CA`
remain in series IDs and provider requests. Keep the entire saved
`identifier_to_api` for replay because a provider can use multiple feeds.

Audit an existing registry from the project root. The default command is read-only.

```sh
.venv/bin/python -m src.harmonize_registry
```

For older registries see the [migration and field guide](SERIES_WORKFLOW.md#harmonization-across-catalogs)
before applying changes. Opening a registry does not automatically rewrite labels.

## Deploy a snapshot

Treat snapshots as private. The script excludes general series listed in
[deployment_holds.json](config/deployment_holds.json), but other tables and
metadata may contain sensitive or restricted content. Review before sharing.

After a refresh has committed and all writer connections have closed, run
this from the repository root or add it as the last step of your refresh job.

```sh
uv run python -m src.deploy
```

The [deployment script](src/deploy.py) copies all three catalogs into a
UTC-timestamped file under `DEPLOYMENT_DIR` in [config/data_path.py](config/data_path.py).
Only the staged copy is filtered. A series needs at least one numeric observation
or a complete interest rate range. Zero counts as a value. Gaps in a qualifying
series are preserved. Empty definitions and their observations stay in the source
registry and automatically qualify on a future deployment after data arrives.
The script checks that DuckDB can open the copy, then atomically switches the
`deployment/metadata.duckdb` symlink to it. If a writer holds the source
lock or a write-ahead log remains, the command fails and the previous
snapshot stays available. Retry after the writer has closed cleanly.

Clients can read the snapshot while Conduit writes to the original.
Resolve the link on each new connection to pick up the latest version.

```python
import duckdb
from config.data_path import DEPLOYMENT_DIR

path = (DEPLOYMENT_DIR / "metadata.duckdb").resolve(strict=True)
with duckdb.connect(str(path), read_only=True) as client:
    print(client.execute("SHOW TABLES").fetchall())
```

Open connections keep their original snapshot. Each run retains a full
copy, so remove older timestamped files when clients no longer need them.
Keep the file targeted by the symlink. The deployment folder is ignored by Git.

## Local state

`open_registry()` opens **`data/metadata.duckdb`** relative to the repository.
It can create tables or migrate an older schema, including when invoked by
local search. For strictly read-only inspection of an existing file, use
`duckdb.connect("data/metadata.duckdb", read_only=True)` from the root.

The file contains three independent catalogs. Each observation table joins
to its own metadata table on `series_id`.

| Catalog | Definitions and summaries | History | Python API |
| --- | --- | --- | --- |
| General | `series_metadata` | `observations` | `src.database`, `src.local_series` |
| Sovereign yields | `bond_metadata` | `bond_observation` | `src.bonds` |
| Interest rates | `interest_rate_metadata` | `interest_rate_observation` | `src.interest_rates` |

- `series_metadata` has one row per qualified ID. It includes JSON request
  parameters, evidence, curated descriptors and the latest download summary.
- `observations` holds dated values keyed by `(series_id, date)`. Refresh
  revises returned dates and retains dates omitted by the provider.

The CSV and JSON exports, `data/raw/`, `data/search/` and `output/` contain
local files such as snapshots, logs and charts. They can differ from the
current registry.
