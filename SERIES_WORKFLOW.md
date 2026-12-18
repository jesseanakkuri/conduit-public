# Series discovery and storage workflow

This walkthrough and the metadata review CLI apply to `series_metadata` and
`observations`. For sovereign yields, bill auctions, policy rates and overnight
benchmarks, use the [bond and rate catalogs](PROVIDERS.md#bond-and-rate-catalogs).

Follow [setup](README.md#setup) and set `FRED_API_KEY` first. Run the Python snippets in one session. The registration and refresh steps write to the default registry. Use the [in-memory example](README.md#offline-quickstart) for practice.

Suppose someone asks for the **US consumer price index** and chooses FRED as the source. The process has four stages. Each stage passes an identifier or parameters to the next.

```mermaid
flowchart LR
    A["Search for CPI"] --> B["Select a series"]
    B --> C["Get provider metadata"]
    C --> D["Harmonize and register metadata"]
    D --> E["Download observations"]
    E --> F["Save observations and update summary"]
```

## Harmonization across catalogs

[config/harmonization.py](config/harmonization.py) contains the canonical
labels and aliases in `VOCABULARY`. Its `CATALOG_FIELDS` maps each table
column to a vocabulary. Use the catalog keys `series`, `bond` and
`interest_rate` when inspecting this mapping.

| Scope | Controlled fields |
| --- | --- |
| All three | Provider, geography, unit and frequency |
| General | Concept, seasonal adjustment, scalar unit, price basis, stock or flow, measure type, annualization and reference period |
| Bonds and rates | Currency, tenor and compounding |
| Bonds | Collection, issuer, instrument, yield type, maturity convention, market, construction, quotation basis, inflation adjustment and proxy geography |
| Rates | Collection, collateral type, rate construction, looking direction and day-count convention |

General live discovery and metadata lookup retain source evidence. General
registration and descriptor edits resolve labels. Bond and rate
`definitions()` produce canonical descriptors and their respective
`register()` methods validate incoming definitions again, including exported
records. Nulls remain unknown where permitted by the schema. Unknown labels
raise an error. The general metadata review CLI only targets general descriptors.

```python
from config.harmonization import list_values, resolve_fields

print(list_values("tenor"))
assert resolve_fields({"geography": "CA", "currency": "Canadian dollar",
                       "tenor": "10 years", "yield_type": "YTM"}) == {
    "geography": "Canada", "currency": "CAD", "tenor": "10Y",
    "yield_type": "yield_to_maturity",
}
```

Use `bond_collection` or `rate_collection` for the two collection vocabularies.
The bond column `proxy_for` uses the geography vocabulary. Preserve distinct
conventions such as `12M` and `1Y`, `percent per annum` and `percent`, and
`ACT/360` and `ACT/365`. Benchmark names, boolean security flags, explanatory
text, source URLs, IDs and request payloads retain their original forms.

### Migrate an existing registry

Run the audit first. It reports changed row counts and affected columns.
For a different database, append `--database path/to/metadata.duckdb` to
each command. Use a complete registry containing all three catalogs.

```sh
.venv/bin/python -m src.harmonize_registry
```

Before applying, close other writers and retain a backup of the checkpointed
database. Review any unknown labels against the source. Correct a mistaken
descriptor or register a verified synonym in its field before rerunning.

```sh
.venv/bin/python -m src.harmonize_registry --apply
.venv/bin/python -m src.harmonize_registry
```

[The migration](src/harmonize_registry.py) validates all three tables before
updating changed columns in one transaction. An error rolls back the changes.
A second audit should report zero pending rows. Re-registration preserves
existing rows, so it cannot replace this migration. No observation, summary,
ID, evidence or request is rewritten. No provider calls are made.
Coverage exports and [deployed snapshots](README.md#deploy-a-snapshot)
retain their earlier contents until rebuilt separately.

## 1. Discovery finds candidates

The LLM calls the shared `discover()` function:

```python
from src.connection.series import discover

hits = discover("fred", "consumer price index", limit=10)
hit = next((h for h in hits if h["parameters"]["series_id"] == "CPIAUCSL"), None)
if hit is None:
    raise LookupError("Refine the search to find CPIAUCSL before continuing")
```

For FRED, the calls are:

```text
discover()
  → _matches()
    → us_fred.search_timeseries()
      → FRED search API
```

`discover()` returns a list with the same outer structure used for other providers. A result looks like this, with values supplied by FRED:

```python
{
    "agency": "fred",
    "title": "Consumer Price Index for All Urban Consumers: All Items in U.S. City Average",
    "parameters": {
        "agency": "fred",
        "series_id": "CPIAUCSL"
    }
}
```

The LLM examines the candidates and selects one. CPI has many variants, including measures for different populations, components, frequencies, and seasonal adjustments. Selecting the right one is part of discovery.

The `parameters` object identifies the selected provider series and can be passed directly to the next functions. Discovery does not save anything to the database.

The first discovery step varies by provider. For example, Statistics Canada searches table titles and then resolves dimension choices into a series coordinate. e-Stat returns indicator variants with their frequency, region, and seasonal codes. Both obtain their catalogues live.

## 2. Metadata describes the selected series

After choosing a result, the LLM calls:

```python
from src.connection.series import get_metadata

metadata = get_metadata(**hit["parameters"])
```

For FRED, the calls are:

```text
get_metadata()
  → us_fred.get_series_metadata()
    → FRED series metadata API
```

The returned record contains the provider's series ID, title, frequency, units, seasonal-adjustment label, and other fields where available. It also includes:

- `identifier_to_api`, containing the parameters needed to retrieve the series again.
- `evidence`, containing the provider metadata used to understand and classify the series.
- Fields such as `concept`, `price_basis`, and `stock_flow`, which may need interpretation and can remain `None`.

For CPI, the LLM would inspect the evidence to establish details such as whether the series is an **index level** or a **rate of change**, and what its reference base is. Those distinctions matter even when titles look similar. The metadata function returns information for the LLM to assess. It does not itself perform that assessment.

## 3. Harmonization and registration save the definition

Before writing metadata, the LLM checks the controlled vocabulary in `config/harmonization.py`:

```python
from config.harmonization import list_values

print(list_values("concept"))
print(list_values("geography"))
print(list_values("measure_type"))
```

For example, `US` resolves to the existing canonical geography `United States`. The vocabulary already maps `CPI` to `consumer price index`. Check aliases before adding a new label.

```python
from config.harmonization import resolve_fields

assert resolve_fields({"concept": "CPI"}) == {"concept": "consumer price index"}
```

`register_value(field, value, aliases=...)` rewrites the vocabulary in
`config/harmonization.py`. Use it only for a verified new value or synonym.
Matching is field-specific and ignores case and separator differences.
For ambiguous units such as “dollars”, check the currency in the source.

Check the title, unit, reference period and adjustment before running this example. The LLM then calls `register()` with the metadata, any classifications it has established, and its rationale:

```python
from src.database import open_registry, register

with open_registry() as db:
    series_id = register(
        db,
        metadata,
        descriptors={
            "concept": "consumer price index",
            "geography": "United States",
            "measure_type": "index",
            # Use these only if the provider confirms this index base.
            "unit": "index",
            "reference_period": "1982-1984=100",
        },
        rationale="CPIAUCSL title identifies US all-items CPI. Units give the index base.",
    )
```

The calls are:

```text
open_registry()
  → opens DuckDB and ensures the tables exist

register()
  → resolve_fields()
    → checks canonical values and aliases
  → inserts the series_metadata row
```

`register()` creates a provider-qualified primary key such as `fred:CPIAUCSL`. It saves the exact download parameters in `identifier_to_api`, along with descriptive fields and the provider evidence. An unregistered vocabulary value causes validation to fail so it can be reviewed first. Re-registering an existing ID preserves its existing record.

For a real CPI record, the LLM must also check the provider's unit and seasonal-adjustment wording against the vocabulary. If a provider value cannot be resolved, it must supply a supported interpretation or register the genuinely new value. The example classifications above show the workflow and should be confirmed against the particular result selected.

## 4. Download retrieves observations, and refresh saves them

A download can be made directly from the discovery result:

```python
from src.connection.series import download

series = download(**hit["parameters"])
```

For FRED, the calls are:

```text
download()
  → _observations()
    → us_fred.get_timeseries()
      → FRED observations API
```

`download()` converts the response into a common format:

```python
{
    "agency": "fred",
    "parameters": {"agency": "fred", "series_id": "CPIAUCSL"},
    "observations": [
        {"date": "2024-01-01", "value": 0.0},
        # Additional observations
    ],
    "downloaded_at": "..."
}
```

The observation above is illustrative, including its value. Actual values come from the provider. The function returns dates and numeric or null values in chronological order. Calling `download()` alone does not save them.

To fetch and save observations for a registered series, the LLM calls:

```python
from src.database import open_registry, refresh

with open_registry() as db:
    record = refresh(db, series_id)
```

The calls are:

```text
refresh()
  → get_record() reads identifier_to_api from series_metadata
  → download() retrieves and normalizes observations
  → store_download() upserts observations and updates the summary
```

The `observations` table uses `(series_id, date)` as its primary key. A refresh inserts new dates and updates values for dates already stored, allowing provider revisions to be captured. It writes the observations and updates `last_downloaded`, `last_date`, and `last_value` in one transaction. The current summary uses the **latest non-null saved value**. Dates absent from a later response remain in the table.

If you already have a download, use this **instead of refresh** to avoid another request.

```python
from src.database import store_download, get_record, update_descriptors

with open_registry() as db:
    record = store_download(db, series_id, series)
    saved = get_record(db, series_id)
```

Parameters must equal the saved definition, and duplicate dates are rejected.
An older download can be skipped by the timestamp check. A missing value
on a returned date can overwrite an earlier value with NULL. This table keeps
one value per date, so it cannot reconstruct earlier revisions.

Registration alone never inserts observations, even if the metadata contains
a download summary. For a deliberate correction use
`update_descriptors(db, series_id, changes, rationale=reason)` inside an open
connection. It validates the supplied fields and appends the edit to
`metadata_evidence.descriptor_updates`.

Once a series is registered, a future LLM only needs its saved `series_id` to call `refresh()`. The registry supplies the provider-specific download parameters, and the saved metadata explains what the series represents.

## Review missing metadata

Run the review workflow on demand. It prepares the records, missing fields, current
vocabulary, saved provider evidence, and instructions for an LLM:

```bash
.venv/bin/python -m src.metadata_review review > /tmp/metadata-review.json
# Or focus on one registered series:
.venv/bin/python -m src.metadata_review review --series-id 'fred:GDPC1'
```

Give the JSON to an LLM to review. The LLM can consult the saved metadata and
additional sources when needed. It should distinguish a field that does not
apply from one whose value is unknown, explain each proposal, and identify the
evidence used. A `null` proposal leaves the field unresolved. The review
command itself prepares the input and does not call an LLM.

The LLM returns a JSON list using this format. This is a hypothetical example,
so its classification must be checked for the actual series.

```json
[
  {
    "series_id": "example:series",
    "field": "stock_flow",
    "value": "not_applicable",
    "reason": "The source describes this observation as a ratio.",
    "sources": ["metadata_evidence.provider: measure description"]
  },
  {
    "series_id": "example:series",
    "field": "reference_period",
    "value": null,
    "reason": "The available metadata does not establish a reference period.",
    "sources": ["metadata_evidence.provider"]
  }
]
```

To apply a reviewed JSON list, run:

```bash
.venv/bin/python -m src.metadata_review apply /path/to/proposals.json
```

Values must already exist in the harmonization vocabulary. Inspect
`list_values(field)`, then use `register_value()` if a genuinely new value is
needed. The application checks that each target is still NULL and writes all
proposed values and their reasons and sources in a single transaction.
It preserves existing evidence and records each applied review under
`metadata_evidence.metadata_reviews`. Unknown values stay NULL.
