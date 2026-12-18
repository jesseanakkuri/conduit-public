# Provider and search reference

For government yields and interest rates, jump to the [specialized catalogs](#bond-and-rate-catalogs).

## Discover and download a series

Run from the project root after [setup](README.md#setup). Use the agency keys in the [provider index](README.md#provider-index). Live examples depend on provider availability. Inspect the results before selecting a series. Examples that use the first result assume a match.

```python
from src.connection.series import discover, download

hits = discover("fred", "unemployment rate", limit=5)
if hits:
    hit = hits[0]
    series = download(**hit["parameters"])
    for observation in series["observations"]:
        print(observation["date"], observation["value"])
```

Discovery returns a JSON-compatible list of objects with `agency`, `title`, and `parameters`. An empty list means no matches. Select a title and pass its entire parameters object to download. The response contains `agency`, the same `parameters`, and chronological `observations` with ISO dates and numeric or null values. Values retain the provider's units and scale. Dates label reporting periods using the underlying connector's convention.

ONS and FRED search their live catalogues. e-Stat searches the live indicator catalogue and returns Japan-wide variants with frequency and seasonal adjustment in the title. Statistics Canada searches live **table titles**, resolves dimension members against live metadata, and checks candidate coordinates before returning series. Narrow large tables with optional exact member names. Each StatCan download requests the most recent 10,000 periods by default.

```python
hits = discover(
    "statcan", "Labour force characteristics, monthly, seasonally adjusted and trend-cycle",
    members={
        "Geography": "Canada",
        "Labour force characteristics": "Unemployment rate",
        "Gender": "Total - Gender",
        "Age group": "15 years and over",
        "Statistics": "Estimate",
        "Data type": "Seasonally adjusted",
    },
)
```

## Japan Cabinet Office

Japan's Cabinet Office quarterly national accounts can also be selected using
`discover("japan_cabinet", key)`. Supported keys are
`private_consumption_real`, `government_consumption_real`, `fixed_capital_real`,
`exports_real`, `imports_real`, `inventories_real`,
`residential_investment_real`, `nonresidential_investment_real`,
`machinery_investment_real`, `intellectual_property_real`, and `compensation`.
The connector locates the latest GDP release and checks table headings and
currency scale on each download. Values are seasonally adjusted annual rates
in billions of yen; the real series use the release's chain-volume reference
year. Private nonresidential investment excludes public investment, while the
machinery category excludes separately reported transport equipment.

The Japan Cabinet Office release reader supports the quarterly reference
series `"household_disposable_income"` and `"household_saving_rate"`. Income
is a seasonally adjusted annual rate in billions of yen; the saving ratio is
net saving divided by disposable income plus the pension entitlement adjustment.
Households include private unincorporated enterprises.

## Other release shortcuts

For Australia's household gross disposable income, use
`discover("abs", "household_disposable_income")`. This reads the ABS quarterly
release workbook and validates the series ID, unit and seasonal adjustment
before returning observations. Values are in millions of Australian dollars.

Istat quarterly GDP release tables are available via `discover("istat_it", key)`
with `gdp_real`, `private_consumption_real`, `government_consumption_real`,
`fixed_capital_real`, `imports_real`, `exports_real`, `residential_real`,
`machinery_real`, `intellectual_property_real`, or `gdp_deflator`. The latest
release workbook is discovered through Istat's official feed and its headings,
units and quarterly level block are checked. These press-release tables carry a
shorter history than the full Istat data warehouse.
The separate quarterly sector-account release also supports
`household_disposable_income`, `household_saving_rate`, and
`corporate_operating_surplus`; the latter is for nonfinancial corporations.

Norway's quarterly gross national income is available as
`discover("ssb", "gross_national_income")` from the official sector-accounts
release table. The table supplies only the most recent quarters; registry
refreshes retain earlier observations collected from previous releases.

## Request metadata for a selected series

```python
from src.connection.series import discover, download, get_metadata

hit = discover("fred", "real gross domestic product", limit=1)[0]
params = hit["parameters"]
metadata = get_metadata(**params)
series = download(**params)
metadata_with_latest = get_metadata(**params, downloaded=series)
```

Live metadata includes the provider name, native series ID, title, replayable
`identifier_to_api` and raw `evidence`. Fields vary by connector. For example,
FRED supplies unit labels while some release readers also classify the measure.
The registry uses `price_basis` and `stock_flow` for classification. Legacy
`nominal` and `flow` keys in live responses are ignored by registration.

Passing a matching download sets `last_downloaded` and, when available, the
last non-null date and value from that response. This does not store any rows.
See the [storage workflow](SERIES_WORKFLOW.md) for registration and refresh.

## Search and retrieve saved series

Use the local interface to find registered series and read saved data from DuckDB.
It makes no provider API calls.

```python
from src.local_series import discover_local, get_metadata_local, get_observations_local

hits = discover_local("fred", "gross domestic product", limit=5,
                      members={"geography": "US", "frequency": "quarterly"})
if hits:
    metadata = get_metadata_local(**hits[0]["parameters"])
    data = get_observations_local(**hits[0]["parameters"])
    print(metadata["name_from_provider"], data["observations"][-1:])
```

`discover_local(agency, query, limit=10, members=None)` uses the same
arguments as live `discover()`. It searches the registered provider's ID,
title, harmonized metadata, and concept aliases. Every query word must match
a substring or a similar word (similarity of at least 0.8 for words of four
or more characters). Results are ranked by similarity, then series ID.
`members` accepts exact harmonized metadata fields and resolves registered
aliases. Provider-specific dimension filters used in live discovery are not
local metadata filters. Unsupported fields and values raise `ValueError`.

Each hit includes `agency`, `title`, the full saved `metadata`, and local
`parameters` containing the registry `series_id`. Pass these parameters to
`get_metadata_local()` or `get_observations_local()`. The latter returns
chronological date/value observations, the saved provider parameters, and the
last download timestamp. An unknown ID raises `KeyError`; a known series with
no saved observations returns an empty list. Use `refresh()` when new data
should be fetched from the provider.

## BIS, IMF and OECD

Use `search_dataflows(query)` in the corresponding module under
`src.connection`. For BIS use the returned `id`. For IMF and OECD use
`flow_ref` to preserve agency and version. Pass that same reference to
`get_dimensions()` and to shared discovery. Choose one code per non-time
dimension. The connector assembles the ordered key.

```python
from src.connection import imf
from src.connection.series import discover

flows = imf.search_dataflows("WEO")
if flows:
    reference = flows[0]["flow_ref"]
    print(reference, imf.get_dimensions(reference))
    # After inspecting the dimensions, supply your mapping of names to codes.
    # hits = discover("imf", reference, members=selected_codes)
```

See the mocked examples for [BIS](tests/test_bis.py), [IMF](tests/test_imf.py)
and [OECD](tests/test_oecd.py). The codes in those fixtures are illustrative.

## Australian Bureau of Statistics

ABS discovery starts with a dataflow search, followed by inspection of its
ordered dimensions and code labels. Supply one code per dimension to obtain a
downloadable series result.

```python
from src.connection.australia_abs import search_dataflows, get_dimensions
from src.connection.series import discover, get_metadata, download

flows = search_dataflows("apparent consumption of alcohol")
dimensions = get_dimensions(flows[0]["id"])
members = {"TYP": "1", "MEA": "2", "BEVT": "1", "SUB": "4", "FREQUENCY": "A"}
hit = discover("abs", flows[0]["id"], members=members)[0]
metadata = get_metadata(**hit["parameters"])
series = download(**hit["parameters"])
```

The saved parameters include the exact dataflow version and one code per
dimension. Metadata includes selected labels and the latest observation's
provider attributes. An LLM can use those as evidence when filling registry
fields. Register new harmonized units and concepts before storing a new record.
Quarterly periods use the first day of the quarter.

## FRED API key

Set `FRED_API_KEY` in the project-root `.env` file or in the process environment.
The environment variable takes precedence. The local `.env` file is ignored by Git.

## Destatis GENESIS

Set `DESTATIS_API_TOKEN` in the project-root `.env` or the environment. Use
`discover("destatis", query)` to search time-series titles, or pass a GENESIS
series code or code pattern such as `"11111BJ001"`. If the provider's time-series search returns no matches, the connector searches
matching statistics and their linked English catalogue entries. The catalogue function
`src.connection.destatis_de.list_timeseries` supports code patterns.

Use `discover("destatis", "annual_inventories")` for the public sector accounts
workbook (no token required). This returns total economy P.52 in current EUR
billions from 1991 onward, excluding valuables.

Pass a discovery result's parameters to `get_metadata` and `download`.
GENESIS time-series can describe multidimensional tables. Downloads that
contain more than one series raise an error. Narrow them using supported
GENESIS dimension selection parameters in a `filters` dictionary in the
download parameters, then use those same parameters for metadata and registry
identity. Data requiring asynchronous processing or an unsupported period
format raises an error and needs further selection or handling.

## Spain INE

INE discovery accepts an operation code such as `IPC` and returns its first
series, or an exact series code such as `IPC251852`. Search operation names
first when the code is unknown:

```python
from src.connection.ine_es import search_operations, list_timeseries
from src.connection.series import discover, get_metadata, download

operations = search_operations("consumer price index")
hits = discover("ine_es", operations[0]["Codigo"], limit=5)
hit = discover("ine_es", "IPC251852", limit=1)[0]
metadata = get_metadata(**hit["parameters"])
series = download(**hit["parameters"])
```

`list_timeseries(operation_code)` iterates the paginated operation catalogue;
large operations can contain many series. Choose a series carefully using its
title and metadata. The complete INE metadata, including dimensions, unit and
scale, is retained in `evidence`; unsupported classifications remain unset.
Observation dates use the local date encoded by INE in Spain's time zone.
No API key is required.

## France INSEE

The Melodi connector looks up a time series by its exact idBank identifier,
which must be a string so leading zeros are preserved. Melodi's catalogue search
returns datasets, not individual series; use it to explore datasets, and obtain
an idBank from INSEE before selecting a series.

```python
from src.connection.insee_fr import search_datasets
from src.connection.series import discover, get_metadata, download

datasets = search_datasets("population")
hit = discover("insee_fr", "010770930")[0]
metadata = get_metadata(**hit["parameters"])
series = download(**hit["parameters"])
```

The endpoint only returns idBanks available in Melodi. Metadata preserves the
provider's series response in `evidence`. Annual, monthly, quarterly and daily
periods are represented by the first day of the period; unsupported periods or
observations with multiple measures raise an error. No API key is required.

INSEE's Banque de données macro-économiques (BDM) series use SDMX rather than
Melodi. Discover one by its INSEE BDM series ID with the `bdm:` prefix; the
connector preserves the BDM attributes and observation status metadata:

```python
hit = discover("insee_fr", "bdm:001688527")[0]
metadata = get_metadata(**hit["parameters"])
series = download(**hit["parameters"])
```

The BDM reader represents quarterly dates by the first day of each quarter.
The provider's series ID remains the registered INSEE IDBank, so refreshes can
use the saved registry ID without rediscovery.

For a dataset without an available idBank, select a single series using its
dimension codes. A selection containing more than one series is rejected.
These parameters can also be saved in the registry and refreshed:

```python
params = {"agency": "insee_fr", "dataset_id": "DS_CNT_PIB_EQB_RF",
          "filters": {"STO": "B1GQ", "PRICES": "V"}}
metadata = get_metadata(**params)
series = download(**params)
```

INSEE's official quarterly household saving-rate workbook is also available as
`discover("insee_fr", "household_saving_rate")`. The reader checks the workbook's
sheet, column, unit and quarterly periods before returning values; an unexpected
format or missing rate fails for review. The values are in percent and adjusted
for seasonal and working-day effects.

## Italy Istat

Istat uses SDMX dataflows and ordered dimension codes. Search the catalogue,
inspect the dimensions and their codelists, then supply a code for every
dimension. For example:

```python
from src.connection.istat_it import search_dataflows, get_dimensions, get_codes
from src.connection.series import discover, get_metadata, download

flows = search_dataflows("road accidents")
structure = get_dimensions("41_983")
codes = get_codes(structure["dimensions"][2])
hit = discover("istat_it", "41_983", members={
    "FREQ": "A", "REF_AREA": "072006", "DATA_TYPE": "KILLINJ", "RESULT": "F",
})[0]
metadata = get_metadata(**hit["parameters"])
series = download(**hit["parameters"])
```

Saved parameters include the provider, exact dataflow version, and complete
key. Series titles contain the selected codes; codelists provide their labels.
Annual, monthly, quarterly and daily periods are supported, and unsupported
periods or ambiguous series raise an error. No API key is required.

Istat `"annual_compensation"` refreshes a fixed annual 2021–2025 release;
later releases require source reselection.

## Netherlands CBS StatLine

Search English table titles, then inspect a table's properties and dimension
codes to choose one topic and one code for every non-time dimension. CBS
returns tables rather than preselected series.

```python
from src.connection.cbs_nl import search_tables, get_properties, get_dimension
from src.connection.series import discover, get_metadata, download

tables = search_tables("GDP")
properties = get_properties("85879ENG")
types = get_dimension("85879ENG", "TypeOfData")
# Fill in every non-time dimension key from properties with its exact CBS code.
members = {"measure": "GrossDomesticProduct_2", "TypeOfData": types[0]["Key"],
           "frequency": "quarterly"}
hit = discover("cbs_nl", "85879ENG", members=members)[0]
metadata = get_metadata(**hit["parameters"])
series = download(**hit["parameters"])
```

The example selection must include any other non-time dimensions listed in the
table's properties. Dimension keys and values are case-sensitive, including
padding in codes. Saved parameters identify the table, topic, and all selected
dimensions and the optional frequency. For tables with mixed annual, quarterly,
or monthly periods, specify `frequency` as `annual`, `quarterly`, or `monthly`;
it is included in the series identity and preserved on refresh. Without it, mixed
frequencies raise an error. Periods map to the first day of the period;
unsupported periods and duplicate dates raise an error. No API key
is required.

## Swiss Federal Statistical Office

Search dataflows, inspect the ordered dimensions and codelists in the full SDMX
structure, then select one code for every non-time dimension. Use the exact
agency and version returned by the catalogue:

```python
from src.connection.swiss_fso import search_dataflows, get_dimensions, get_data
from src.connection.series import discover, get_metadata, download

flow = search_dataflows("Cross-border commuters of foreign nationality by place of work")[0]
ref = f"{flow['agency']},{flow['id']},{flow['version']}"
info = get_dimensions(flow['agency'], flow['id'], flow['version'])
print(info['dimensions'])
print(info['structure']['data'].get('codelists', []))
# Fill in one exact code for each dimension shown above.
members = {"FREQ": "Q", "SEX": "_T", "GDE_WORK": "8100"}
hit = discover("swiss_fso", ref, members=members)[0]
metadata = get_metadata(**hit['parameters'])
series = download(**hit['parameters'])
```

The saved series selection uses a complete key and rejects rows that do not
match it. Annual, quarterly, monthly and daily periods are supported. No API
key is required. For exploratory queries that may return multiple series, use
`get_data("CH1.GGS", "DF_GGS_2", "1.0.0", "Q..8100",
start_period="2023-Q1")`; empty key components are wildcards. This lower-level
function returns raw CSV rows and is separate from single-series downloads.

The example selects quarterly cross-border commuters, not GDP. Switzerland’s
quarterly GDP is published by [SECO](https://www.seco.admin.ch/en/gross-domestic-product);
the Swiss Stats Explorer catalogue did not list a quarterly GDP dataflow when
checked on 10 December 2026.

## Switzerland SECO quarterly national accounts

SECO publishes a quarterly national accounts CSV and accompanying metadata.
Search the actual series by their English labels or dimension codes, optionally
filtering by `structure`, `type` and `seas_adj`:

```python
from src.connection.series import discover, get_metadata, download

hit = discover("seco", "gross domestic product real", members={
    "structure": "gdp", "type": "real", "seas_adj": "cssa",
})[0]
series = download(**hit["parameters"])
metadata = get_metadata(**hit["parameters"], downloaded=series)
print(series["observations"][-1], metadata["evidence"]["unit"])
```

`cssa` adjusts for seasonal, calendar and sports-event effects; `csa` adjusts
for seasonal and calendar effects; `na` is unadjusted; and `nasa` adjusts for
sports events without seasonal adjustment. Real GDP values are chain-linked
volumes in millions of Swiss francs; the provider metadata states the reference
year. Each discovery and download reads the complete SECO CSV. No API key is
required. The series identity includes all three dimension codes, and the full
adjustment label and unit are retained in metadata evidence.

## Sweden SCB and Norway SSB (PxWeb v2)

Search tables and inspect their JSON-stat metadata before selecting exactly one
code for every non-time dimension. Use `scb` for Sweden and `ssb` for Norway.
The selected series downloads all available periods and can be registered and
refreshed like other series. Annual, quarterly and monthly periods are supported;
mixed or unsupported frequencies are rejected. No API key is required.

```python
from src.connection.pxweb import PxWebV2Client
from src.connection.series import discover, download, get_metadata

client = PxWebV2Client("NO")
tables = client.search_tables("consumer price index")
metadata = client.get_metadata("03013")
print(metadata["id"], metadata["dimension"])
hit = discover("ssb", "03013", members={
    "Konsumgrp": "TOTAL", "ContentsCode": "KpiIndMnd",
})[0]
series = download(**hit["parameters"])
series_metadata = get_metadata(**hit["parameters"], downloaded=series)

# For exploratory multi-series queries, request raw JSON-stat or CSV directly:
raw = client.get_jsonstat2("03013", {
    "Konsumgrp": "TOTAL", "ContentsCode": "KpiIndMnd", "Tid": "top(5)",
})
```

Use the metadata to check current codes and required dimensions; table definitions
can change. `get_dataframe` also accepts the same selections and reads CSV using
pandas. Low-level data requests retain PxWeb's default dimension placement.

## Denmark StatBank

Use Statistics Denmark's StatBank API to search tables and inspect their
variables. Select exactly one code for each non-time dimension to create a
series; all available periods are downloaded. Annual, quarterly and monthly
periods are supported. No API key is required. Attribute data to Statistics
Denmark when reusing it, as required by its [data licence](https://www.dst.dk/en/Statistik/hjaelp-til-statistikbanken/api).

```python
from src.connection.statbank_dk import search_tables, get_metadata, get_data
from src.connection.series import discover, download, get_metadata as series_metadata

print(search_tables("population", limit=5))
print(get_metadata("FOLK1A")["variables"])
hit = discover("statbank_dk", "FOLK1A", members={
    "OMRÅDE": "000", "KØN": "TOT", "ALDER": "IALT", "CIVILSTAND": "TOT",
})[0]
series = download(**hit["parameters"])
metadata = series_metadata(**hit["parameters"], downloaded=series)

# Explore multiple values or output formats directly:
csv = get_data("FOLK1A", {"OMRÅDE": "000", "KØN": "TOT",
                         "Tid": ["2024K1", "2024K4"]}, "CSV")
```

The lower-level data function permits omitted dimensions, which StatBank may
eliminate or default. Single-series discovery requires every non-time dimension
explicitly, so the selection can be reproduced and refreshed.

## Finland StatFin

Statistics Finland's StatFin uses PxWeb API v1. Search the catalogue and use
its returned `table_id`, which includes the subject path and `.px` extension.
Inspect metadata and select one code for every non-time variable; the shared
interface downloads all available periods. Annual, quarterly and monthly
periods are supported; unsupported and mixed periods raise an error.

```python
from src.connection.statfin import search_tables, get_metadata, get_data
from src.connection.series import discover, download, get_metadata as series_metadata

print(search_tables("population", limit=5))
print(get_metadata("vaerak/11rb.px")["variables"])
hit = discover("statfin", "vaerak/11rb.px", members={
    "sukupuoli_9_20180101": "SSS", "contentscode": "vaerak-vaesto",
})[0]
series = download(**hit["parameters"])
metadata = series_metadata(**hit["parameters"], downloaded=series)
```

For exploratory queries `get_data` accepts PxWeb v1 selection objects; for
example `{"filter": "top", "values": ["2"]}` selects the latest two time
periods. Table metadata retains the provider's codes and descriptions; units
and other classifications should be supplied from provider evidence when
registering a series. No API key is required for the public StatFin database.

## Eurostat

Eurostat's JSON-stat API can supply a fully specified single series. Provide
one code for every non-time dimension; metadata retains the returned dataset
and dimension labels. For example, Italy's seasonally and calendar-adjusted
real GDP in chain-linked 2020 euros can be retrieved with:

```python
from src.connection.series import discover, download, get_metadata

hit = discover("eurostat", "namq_10_gdp", members={
    "freq": "Q", "unit": "CLV20_MEUR", "s_adj": "SCA",
    "na_item": "B1GQ", "geo": "IT",
})[0]
series = download(**hit["parameters"])
metadata = get_metadata(**hit["parameters"], downloaded=series)
```

## Belgium Statbel be.STAT

[be.STAT](https://statbel.fgov.be/en/statistics/bestat/faq) publishes data through standard or saved views. Inspect `list_views()`, `list_datasources()`, `get_view(view_id)`, and `get_facts(view_id)` to find a view and its exact column names and member values. Data is fetched as a complete view and filtered locally; large views can therefore be expensive. A saved view must be accessible to the API.

```python
from src.connection import statbel_be
from src.connection.series import discover, download, get_metadata

view = "c42c9c16-9330-437b-9608-13781b795ec1"
facts = statbel_be.get_facts(view)  # inspect columns and values first
hit = discover("statbel_be", view, members={
    "time_column": "Dag", "value_column": "Prijs incl. BTW",
    "Productgroep": "Benzines", "Product": "Benzine 95 RON E5 (€/L)",
})[0]
series = download(**hit["parameters"])
metadata = get_metadata(**hit["parameters"], downloaded=series)
```

Choose every relevant dimension, including numeric-coded dimensions. Use `None` for a null member when the exported facts use it for a total. The connector rejects varying unselected text dimensions and duplicate dates, but cannot infer whether other numeric columns are measures or dimensions. Check the view metadata and filters carefully. Supported periods are ISO dates, ISO months, years, `YYYYQn` quarters, and Dutch abbreviated dates such as `14dec26`; unsupported formats fail explicitly. The example view contains the latest petroleum prices rather than a full history. Metadata includes the original view and selection; units and geography are left unknown unless interpreted from provider evidence.

## European Central Bank

Search ECB dataflows and inspect their ordered dimensions before selecting one code for each non-time dimension. Downloads preserve the ECB's published values and observation attributes; inspect metadata for units and scaling.

```python
from src.connection import ecb
from src.connection.series import discover, download, get_metadata

flows = ecb.search_dataflows("inflation")
info = ecb.get_dimensions("ICP")
for dimension in info["dimensions"]:
    print(dimension["id"], dimension["codes"])
# Select codes from the returned dimensions for the desired series.
members = {dimension["id"]: "YOUR_CODE" for dimension in info["dimensions"]}
hit = discover("ecb", "ICP", members=members)[0]
series = download(**hit["parameters"])
metadata = get_metadata(**hit["parameters"], downloaded=series)
```

A valid combination of codes may have no observations. Discovery records the dataflow version returned by ECB so subsequent downloads use the same structure.

## National Bank of Belgium

Search NBB.Stat SDMX dataflows and inspect the ordered dimensions and their code lists. Discovery requires the exact dataflow agency, ID and version and one code per non-time dimension. Values remain in the provider's units; inspect metadata and observation attributes for scale and status.

```python
from src.connection import nbb_be
from src.connection.series import discover, download, get_metadata

flows = nbb_be.search_dataflows("GDP")
info = nbb_be.get_dimensions("BE2", "DF_QNA_DISS", "1.0")
for dimension in info["dimensions"]:
    print(dimension["id"], nbb_be.get_codes(info, dimension["id"]))
hit = discover("nbb_be", "BE2,DF_QNA_DISS,1.0", members={
    "FREQ": "Q", "ACCOUNT": "1", "INDICATOR": "B1GM",
    "BRANCH": "VZ", "PRICES": "V", "ADJUSTMENT": "N",
})[0]
series = download(**hit["parameters"])
metadata = get_metadata(**hit["parameters"], downloaded=series)
```

This example selects Belgium's quarterly GDP, current prices, unadjusted, in millions of euros. NBB.Stat data reuse may have conditions; see its [data explorer guidance](https://www.nbb.be/en/statistics/contact-and-more-information/nbbstat-data-explorer).

## Ireland CSO PxStat

Use `src.connection.cso_ie.search_tables(query)` to search the collection, then
`get_metadata(matrix)` to inspect dimension codes. Supply one code for every
non-time dimension to `discover("cso_ie", matrix, members={...})`. Pass the
resulting parameters to `download` or `get_metadata`. Downloads retrieve the
full matrix and select the series locally, so large tables can be expensive.
Only annual, quarterly and monthly periods recognized by the PxWeb period
parser are supported. No API key is required.

## Austria Statistik Austria OGD

The Statistics Austria release reader supports `discover("statistik_at", name)`
for `"corporate_operating_surplus"`, `"household_disposable_income"`, and
`"household_saving_rate"`. It locates the latest seasonally and working-day
adjusted institutional-sector ODS workbook on the agency's release page,
checks the named rows and units, and reads the quarterly values. Household data
include nonprofit institutions; the gross saving ratio includes the pension
entitlement adjustment in its denominator.


The free OGD catalogue provides CSV fact files and classification files.
`statistik_at.list_datasets()` lists dataset IDs, `get_metadata(id)` describes
them, `get_data(id)` shows the fact columns and `get_classification(id, column)`
shows classification codes. Choose the time and fact columns, and explicitly
select every other classification or non-fact column:

```python
from src.connection.series import discover, download, get_metadata

hit = discover("statistik_at", "OGD_ake003j_AKEZR_1", members={
    "time_column": "C-A10-0", "value_column": "F-ISIS-1",
})[0]
series = download(**hit["parameters"])
metadata = get_metadata(**hit["parameters"], downloaded=series)
```

The full CSV is downloaded on each call. Additional `F-` fact columns are ignored;
all other columns require an exact code. Time codes can be dates or labels in
their classification file. Supported periods are annual, quarterly, monthly and
ISO daily; unrecognized dates, mixed frequencies and duplicate periods fail.
When a dataset contains multiple frequencies, include `"frequency": "quarterly"`
(or `"annual"`, `"monthly"`, `"daily"`) in `members` to select one. The selected
frequency is part of the series identity. Values use Austrian comma decimals.
Attribute Statistik Austria when reusing OGD.

## Portugal INE

Use `ine_pt.get_catalog()` to inspect the XML indicator catalogue and
`ine_pt.get_metadata(code)` for dimension definitions and codes. Specify every
non-time dimension using the response names `geocod`, `dim_3`, `dim_4`, and so
on. This example selects the Portugal total and both sexes:

```python
from src.connection import ine_pt
from src.connection.series import discover, download, get_metadata

metadata = ine_pt.get_metadata("0012917")  # inspect codes before selecting
hit = discover("ine_pt", "0012917", members={
    "geocod": "PT", "dim_3": "T", "dim_4": "T",
})[0]
series = download(**hit["parameters"])
metadata = get_metadata(**hit["parameters"], downloaded=series)
```

The connector requests all time periods and filters dimensions at the API.
Annual, English monthly, and quarterly labels are supported. Unsupported labels,
duplicate dates and mixed frequencies fail explicitly. Large indicator requests
may be expensive or exceed provider limits. No API key is required.

## Stats NZ Aotearoa Data Explorer

Set `STATS_NZ_API_KEY` in the project `.env` or environment. Search ADE dataflows, inspect their ordered dimensions and codes, and select one code per non-time dimension:

```python
from src.connection import stats_nz
from src.connection.series import discover, download, get_metadata

flows = stats_nz.search_dataflows("manufacturing")
flow = flows[0]
structure = stats_nz.get_dimensions(flow["id"], flow["version"])
print(structure["dimensions"])  # Choose codes using the provider metadata.
# hit = discover("stats_nz", flow["id"], members={"DIMENSION_ID": "CODE", ...})[0]
# series = download(**hit["parameters"])
# metadata = get_metadata(**hit["parameters"], downloaded=series)
```

For a dataset with a `YEAR` or `YEAR_...` dimension whose four-digit codes match their labels, omit that dimension from `members` to retrieve all years. Dates use January 1 as a label for each annual period. For example:

```python
hit = discover("stats_nz", "BDS_BDS_004", members={
    "ANZSIC06_BDS_BDS_004": "TOTAL", "MEASURE_BDS_BDS_004": "ENT_COUNT"
})[0]
series = download(**hit["parameters"])
```

The connector rejects ambiguous year codes whose labels differ from the codes; consult the provider metadata for those datasets. Other non-time dimensions require one code each. Returned dimensions and duplicate dates are checked. Discovery resolves the latest dataflow version and saves the exact version in the parameters. ADE covers selected Stats NZ datasets; CPI and headline GDP are available through the separate headline series support described below. See the [ADE API guide](https://www.stats.govt.nz/tools/aotearoa-data-explorer/ade-api-user-guide/).

### Stats NZ headline indicators

The GDP release also exposes `compensation_nominal`: seasonally adjusted
employee compensation in millions of New Zealand dollars.
The separate experimental quarterly sector-account release supplies
`household_disposable_income` and `corporate_operating_surplus`; the latter
covers non-financial business enterprises. Both are seasonally adjusted and
their experimental status should be considered when using the data.

The connector also supports official published headline series, selected with `discover("stats_nz", name)`, including `"unemployment_rate"`, `"cpi"`, and `"gdp"`. Download and registry refresh use the returned parameters as usual. CPI is the all-groups index (not seasonally adjusted); GDP is the seasonally adjusted chain-volume production measure in millions of NZ dollars. The unemployment rate is the total seasonally adjusted series from the Stats NZ indicator chart, which contains a rolling, limited history. CPI and GDP refreshes locate the latest matching release CSV in the Stats NZ download catalogue; changes to provider formats or definitions cause a failure requiring review. Quarter dates label the first day of the quarter.

The same GDP release also supplies `gdp_nominal`, `gdp_deflator`, `private_consumption_real`, `government_consumption_real`, `fixed_capital_real`, `inventories_real`, `residential_investment_real`, `nonresidential_investment_real`, `machinery_investment_real`, `intangible_investment_real`, `exports_real`, `imports_real`, and `national_income_real`. These are seasonally adjusted quarterly series; private consumption includes nonprofit institutions serving households. Each download verifies the provider's exact series reference, sector or asset label, units and scale before accepting observations.

```python
hit = discover("stats_nz", "cpi")[0]
series = download(**hit["parameters"])
```

## Singapore Department of Statistics (SingStat)

The SingStat Table Builder API needs no key. Search tables with `singstat_sg.search_tables("consumer price index")` and inspect their rows with `singstat_sg.get_metadata("M213751")`. The shared interface accepts a table ID and returns its individual series; keyword searches find matching tables and expand their series. Series numbers are strings, including numbers such as `"1.0"`.

```python
from src.connection import singstat_sg
from src.connection.series import discover, download, get_metadata

tables = singstat_sg.search_tables("consumer price index")
rows = singstat_sg.get_metadata("M213751")["row"]
hits = discover("singstat", "M213751", limit=10)
hit = next(item for item in hits if item["parameters"]["series_no"] == "1")
series = download(**hit["parameters"])
metadata = get_metadata(**hit["parameters"], downloaded=series)
```

Downloads request the complete selected series. Annual, half-yearly, quarterly and monthly periods are labelled using the first day of the period; unsupported period formats fail explicitly. Metadata preserves the provider's table and row descriptions, including units and footnotes, for interpretation. No geography is inferred automatically. The API uses browser-like request headers as recommended by [SingStat](https://tablebuilder.singstat.gov.sg/faq).

## Hong Kong Census and Statistics Department

No API key is needed. Search DATA.GOV.HK for C&SD Web Tables, then inspect the variable code, presentation, frequency and any additional dimensions returned by C&SD before selecting a series:

```python
from src.connection import censtatd_hk
from src.connection.series import discover, download, get_metadata

tables = censtatd_hk.search_tables("consumer price index", limit=25)
choices = censtatd_hk.list_series("510-60001")
hit = discover("censtatd", "510-60001", members={
    "sv": "CC_CM_1920", "svDesc": "Index", "freq": "M"
})[0]
series = download(**hit["parameters"])
metadata = get_metadata(**hit["parameters"], downloaded=series)
```

The catalogue returns results page by page; `limit` and `offset` apply to all matching datasets before non-Web-Table results are filtered out. It uses DATA.GOV.HK's live CKAN `package_search`, which works currently but is not listed among the supported endpoints in its published guide. C&SD's JSON exposes variable codes but not necessarily their descriptive labels; additional dimensions such as industry include labels when supplied: consult the original Web Table and notes before interpreting a code. The connector preserves table notes and observation flags in metadata. Annual, quarterly and monthly dates label the first day of the reporting period. Rolling three-month (`M3M`) dates label the first day of the ending month; unsupported frequencies fail explicitly. See the [C&SD API guide](https://www.censtatd.gov.hk/en/API_Guide.html).


## Derived Eurostat volumes

Use `discover("eurostat_derived", "final domestic demand", members={"geo": "AT"})`
or the concept `"nonresidential fixed investment"`. These are local estimates.
The connector downloads unadjusted quarterly current and previous-year prices
from Eurostat. It adds total consumption (P3) to fixed investment (P51G) for
final domestic demand, or removes dwellings (N111G) from P51G for nonresidential
investment across all sectors. It applies [annual overlap](https://ec.europa.eu/eurostat/cache/metadata/en/namq_10_esms.htm)
to each aggregate, with 2020 as reference year. Results are in millions of
national currency. They may differ from national chain-linking methods.
Registration evidence retains input observations and selections at registration.
Refresh retrieves the components again. The calculation requires a complete
reference year and complete intervening years.

## Other national accounts calculations

Use `discover("derived_accounts", "GB_demand")` with a recipe from
`src/connection/derived_accounts.py`. The normal metadata, download and
refresh functions retrieve each component. Registration evidence retains
the inputs and their order. For quarterly volumes the connector multiplies
each component by its previous calendar year's ratio of current-price to
volume totals. It combines these revalued components before annual-overlap
linking to 2020. This is a local estimate. Actual published price weights
and seasonal adjustment of aggregates can differ. Belgium uses annual
Eurostat previous-year prices directly. The first year's weights require
four complete quarters.

The US and Norwegian surplus recipes add consumption of fixed capital to
net operating surplus for nonfinancial corporations. New Zealand's net
household saving rate uses net disposable income plus the pension adjustment.
Japan's separate `japan_cabinet` recipe `annual_operating_surplus` uses
the 2024 calendar-year accounts release. Future years require a new workbook.

### Hong Kong machinery investment

Use `discover("derived_accounts", "HKG_machinery_pwt110")` for the annual
1960–2023 research estimate. The [Penn World Table 11.0](https://www.rug.nl/ggdc/productivity/pwt/?lang=en)
capital detail workbook reports current-price machinery and non-transport
equipment investment (`Ic_Mach`) and its investment price index (`Ip_Mach`).
Divide the first by the second and rebase to 2021 = 100. This excludes
transport equipment. The download uses a fixed release, so adding later
years requires reviewing a newer vintage. The workbook's combined structures
and residual other assets do not identify dwellings or intellectual property.

## Bond and rate catalogs

Use `definitions()` to list supported selections offline, even with an empty
database. Use the matching module's `get_record(db, series_id)` to inspect
a registered selection. General `discover_local()` and `src.database.refresh()`
operate on a different pair of tables, even when the source is FRED, ECB or BIS.

Both catalogs use [harmonized labels](SERIES_WORKFLOW.md#harmonization-across-catalogs).
Filter on canonical geography names in Python and SQL. Older copies need the
[registry migration](SERIES_WORKFLOW.md#migrate-an-existing-registry).
The `provider` key describes the source. For example, SOFR uses `nyfed`
and a FRED request. Bank of Canada curves and benchmarks share `boc` as
provider and use distinct `boc_zero` and `boc` requests. Always replay
`identifier_to_api` unchanged. Provider keys alone cannot reconstruct a request.

### Choose a series offline

```python
from src import bonds, interest_rates

for item in bonds.definitions():
    if item["geography"] == "Canada" and item["tenor"] == "10Y":
        print(item["series_id"], item["yield_type"])

for item in interest_rates.definitions():
    if item["benchmark"].startswith("SOFR"):
        print(item["series_id"], item["collection"], item["unit"])
```

Canada has both a fitted 10-year spot rate (`CA.boc_zero.curve.10Y`) and
a benchmark yield to maturity (`CA.boc.curve.10Y`). SOFR appears as an
overnight rate, backward-looking averages and an index. Select the collection
and check `methodology` before comparing values. Euro area bond proxies use
`geography="Euro area"` and `proxy_for="Germany"`. Their IDs retain `U2`.
Shared euro area policy rate IDs retain `XM` with the same canonical geography.

### Read saved history without refreshing

This example requires an existing registry with the specialized tables.
It reads both catalogs without network access or schema changes.

```python
import duckdb
from src.database import DATABASE

with duckdb.connect(str(DATABASE), read_only=True) as db:
    yields = db.execute("""
        SELECT m.series_id, m.yield_type, o.date, o.value
        FROM bond_metadata AS m JOIN bond_observation AS o USING (series_id)
        WHERE m.geography = 'Canada' AND m.tenor = '10Y' AND o.value IS NOT NULL
        QUALIFY row_number() OVER (PARTITION BY m.series_id ORDER BY o.date DESC) = 1
        ORDER BY m.series_id
    """).fetchall()
    ranges = db.execute("""
        SELECT date, value, lower_bound, upper_bound
        FROM interest_rate_observation
        WHERE series_id = ? AND lower_bound IS NOT NULL
        ORDER BY date LIMIT 5
    """, ["JP.bis.administered.call_target"]).fetchall()
    print(yields, ranges)
```

The first query returns each yield's latest available date. Check dates
before calculating a spread. The second shows why filtering on `value IS NOT NULL`
can drop valid target ranges. For Japan, the administered series restores
the 0–0.1% range for non-null BIS midpoints from 21 March through 31 July
2024. Use `JP.boj.overnight.TONA` for the observed overnight rate.

### Save or refresh a selection

Both modules expose `register`, `get_record`, `refresh` and `store_download`.
Open the database with `src.database.open_registry()` to initialize all
three schemas. Registration inserts a definition without fetching data.
Reusing an ID preserves its saved metadata and rejects a conflicting request.
Refresh uses the saved request. To reuse a completed download, pass its
result to the matching module's `store_download(db, key, result)`.

Both stores reject mismatched requests and duplicate dates, skip older
downloads and update history and summary together. An explicit null can
replace a prior value. Omitted dates remain stored. For bills check
`bond_observation.source_url` for report provenance. For interest rates,
`date` is the reference date and `publication_date` can be unknown.

## Sovereign bond yields

The bond catalog uses its own tables and Python API. Use `src.bonds.definitions()`
to discover supported selections. The curves include Canadian benchmarks as
separate series. Filter by `yield_type` as well as geography and tenor. All values
are annual percentages, and the original quotation and compounding conventions
remain separate. An unknown convention is stored as NULL.

Longer curve selections include 15Y, 20Y, 25Y and 30Y for Canada, Germany,
France, Japan and the UK. Japan also has 40Y and the UK adds 35Y and 40Y.
The US offers 20Y and 30Y. For example, use `GB.boe.curve.40Y` or
`US.fred.curve.30Y`. Australian F17 ends at 10Y.

| ID prefix | Request agency | Source and measurement |
| --- | --- | --- |
| CA | boc_zero, boc | Bank of Canada fitted zero rates, benchmark bonds, daily mid-market bills and auction averages |
| DE | bundesbank | Daily Federal ZST spot rates |
| U2 | ecb | Euro area AAA spot rates, proxy_for Germany at 3M and 6M |
| FR | bdf, aft | Webstat TEC yields and AFT weighted bill auction rates |
| US | fred | H.15 Treasury par curve and discount-basis secondary bills, including 4W |
| JP | mof, mof_bills | Ministry of Finance constant-maturity JGB yields and bill yields at average price |
| GB | boe, dmo | Bank of England nominal spot rates and DMO weekly bill tender averages |
| AU | rba | RBA F17 spot rates, including the pre-2017 archive |

For read-only queries use `duckdb.connect(str(DATABASE), read_only=True)`.
To register and refresh a selection use the following code.

```python
from src import bonds
from src.database import open_registry

db = open_registry()
try:
    selection = next(m for m in bonds.definitions() if m["series_id"] == "U2.ecb.curve.3M")
    key = bonds.register(db, selection)
    print(bonds.refresh(db, key)["last_value"])
finally:
    db.close()
```

An existing record needs only its series ID for `bonds.refresh(db, key)`.
With exported metadata, pass the decoded `identifier_to_api` dict to
`src.connection.bonds.download(**request)` or register the full definition first.
Use a fresh shared `cache={}` per batch to read each shared workbook once.
FRED requires the usual API key. The UK archive uses curl. The BoE and RBA
archives and Japanese bill history may lag the market. Canadian 1M auctions
ended in July 2025. Source missing values stay NULL and omitted dates survive
updates. Use `last_date` for the latest available observation.

### Weekly debt office reports

AFT and DMO histories are partial. Direct refresh reads the AFT latest page
or the latest Friday's DMO D2.2A report. Both sites may challenge automated
requests. For backfills or blocked downloads, pass `reports={url: text}` to
`bonds.refresh(db, key, reports=reports)` with official HTTPS report URLs as keys.
Use extracted DMO report text including the week ending, maturity headings
and average yields. For AFT use the English BTF table with one line each for
term headings, auction dates, issue weeks and weighted average rates.
AFT may auction several issues in a term category. The connector selects
the one closest to 13, 26 or 52 weeks and rejects ties. The original report URL
is stored on each imported observation. Missing auction dates are never filled.

## Interest rates

Use `src.interest_rates` with `interest_rate_metadata` and `interest_rate_observation`.
These series have their own catalog alongside the bond catalog. For read-only queries
use `duckdb.connect(str(DATABASE), read_only=True)` with `DATABASE` from `src.database`.

| Collection | Coverage |
| --- | --- |
| policy_history | BIS WS_CBPOL 1.0, daily historical instruments for CA, DE, FR, XM, US, GB, JP and AU |
| administered | Canadian target and band limits, ECB deposit, main refinancing and marginal lending rates, US target bounds, IORB and ON RRP offering rate, UK Bank Rate, Japanese call target and Australian target |
| overnight | CORRA, €STR (ESTR), EFFR, SOFR, SONIA, TONA and AONIA |
| compounded_average | Published realized €STR 1W/1M/3M/6M/12M and SOFR 30D/90D/180D |
| compounded_index | Official CORRA, €STR, SOFR, SONIA and Australian cash rate total return indices in original units |

Use Germany and France through 1998 and the shared Euro area from 1999.
The corresponding ID prefixes are DE, FR and XM.
The BIS history follows policy regime changes. The modern Japanese call target
uses the BIS history from 21 March 2024 with the initial BOJ range restored.
The BOJ API FM01 series STRDCLUCON provides the actual overnight call rate.
QUICK's TONA index and averages require separate permission for system ingestion.

Rates are annual percentages. Index levels have distinct base values.
In Australia and Japan the early target ranges have `lower_bound` and
`upper_bound` with NULL `value`. The US target bounds are individual series.
Dates follow provider reference dates. Publication dates remain NULL unless supplied.
Daily series use provider calendars. No values are carried across missing dates.
Future effective dates wait for a later refresh. Summaries use the latest non-null scalar.

Use the series ID for refresh. The following example replays the saved BOJ request.

```python
from src import interest_rates as rates
from src.database import open_registry

with open_registry() as db:
    key = "JP.boj.overnight.TONA"
    record = rates.refresh(db, key)
    print(record["last_date"], record["last_value"])
```

For a new database, iterate over `rates.definitions()` and call
`rates.register(db, definition)` before refreshing the returned key.
A fresh dictionary passed as `cache=cache` to refresh calls within a batch
shares UK and Australian releases. The UK reader needs curl. FRED needs
`FRED_API_KEY`. Exported records from `rates.get_record` include a decoded
`identifier_to_api` for `src.connection.interest_rates.download(**request)`.
Use `rates.store_download(db, key, result)` to reuse matching downloads.

## Direct US publishers

The direct connector uses curated keys in `config/us_direct.json`. The old identifiers
are migration references only. Metadata titles are curated and evidence contains
the official retrieval URL, native key and release. General discovery matches a
concept, a native key or an exact legacy macro code.

|Agency|Direct macro selections|Source|
|---|---|---|
|bea|17 national accounts series and an operating surplus calculation|[NIPA quarterly](https://apps.bea.gov/national/Release/TXT/NipaDataQ.txt) and [monthly](https://apps.bea.gov/national/Release/TXT/NipaDataM.txt)|
|bls|18 prices, employment, earnings, vacancies and productivity series|[BLS API](https://www.bls.gov/developers/api_signature_v2.htm)|
|fed|Four industrial production indexes and a saving ratio|[G.17](https://www.federalreserve.gov/releases/g17/) and [Z.1](https://www.federalreserve.gov/releases/z1/)|

```python
from src.connection.series import discover, download, get_metadata
from src import bonds, interest_rates

hit = discover("bea", "A191RC")[0]
data = download(**hit["parameters"])
meta = get_metadata(downloaded=data, **hit["parameters"])
curves_and_bills = list(bonds.direct_definitions())
policy_rates = list(interest_rates.direct_definitions())
```

The specialized definitions use the existing register and refresh functions.
Pass a common cache dictionary to refresh within a batch. The 15 H.15 yields
distinguish discount bills from constant maturities. IORB uses PRATES.
The two federal funds bounds use the Board's effective dates, carried over
calendar days. Review both bounds around December 2015 and December 2016.
Legacy definitions remain replayable by their original requests.

### Phase 1 comparison

With a populated research database, run from the project root with the required baseline series.

```sh
uv run python -m src.phase1 --output output/phase1-run1 --resume-bls data/bls-run1
```

Use a fresh output directory. A retry of an interrupted BLS batch can use the
same resume directory. Choose a new cache for each fresh vintage. BLS retrieves
all 18 series together in ten-year windows from 1913. The optional BLS_API_KEY
environment variable is only sent to BLS. Observe API limits. A rejected
batch stops the build. No FRED fallback is used. The other releases are
shared in memory within the build. BEA dollar millions are converted to
billions. Indexes retain their units. Operating surplus uses the intersection
of W326RC and B456RC and sums them. It has a distinct calculated key.

The source defaults to data/metadata.duckdb and is opened read-only.
The output contains a comparison.csv and a separate metadata.duckdb with
59 direct selections plus three existing nominal BIS series (HK, JP, NZ).
The CSV maps old IDs to the new records. The stage fails on a missing
historical numeric date. Comparisons use relative tolerance 1e-8 or
absolute tolerance 1e-6. The review flag covers prior exceptions and newly
detected differences. Check revisions, definitions and attribution before
any promotion. This is a 62-series review artifact. Keep it separate
from your working registry.

## Phase 2 publisher comparison

Run `python -m src.phase2 --output output/phase2-new` with a fresh destination.
The build reads the original registry in read-only mode, downloads each release
once per run and publishes a separate metadata.duckdb and comparison.csv only
after checking every baseline date for all 36 candidates. No FRED API calls
or writes to the original registry are needed.

Use `discover("census", "RSXFS")` for adjusted monthly retail sales in millions
of dollars, or `discover("world_bank", "SLEMPTOTLSPZSHKG")` for the Hong Kong
employment ratio. Exact legacy codes or publisher keys in config/phase2.json
also select the curated OECD and IMF queries. Pass the hit's parameters to
get_metadata and download. OECD values include the UNIT_MULT factor. IMF US
quarterly investment is converted to millions. The New York Fed rate catalog
uses interest_rates.phase2_definitions(). EFFR includes a Federal Reserve H.15
observation on 2002-02-18. SOFR averages and index include indicative history
before 2020-03-02. Repeated Treasury overnight repo operations must agree on
the daily offering rate. See config/publisher_urls.json for source URLs.
