# Coverage reporting

Run from the project root after [setup](README.md#setup). Use a populated
Conduit database containing all three catalogs. The two commands below
read DuckDB in a single read-only transaction. Neither calls external
providers. To collect new observations first, use the existing
[general series](SERIES_WORKFLOW.md) or [bond and rate](PROVIDERS.md#bond-and-rate-catalogs)
refresh workflow.

## Update the dashboard and all tables

```sh
.venv/bin/python -m src.coverage_dashboard
```

Open `output/coverage/Coverage.html` in a
browser. Bookmark the path printed by the command. The HTML contains the
complete report and runs without a server. An open page shows the previous
snapshot until you reload it. The script stages the files in the destination
directory, replaces each CSV and publishes the HTML last.

1. **Ranking** shows countries in descending total score order. Select a
   category score to inspect that country and category.
2. **Category detail** includes empty categories, counts by frequency,
   score components and the shortest, median and longest history. The three
   endpoints summarize the distribution of individual last usable dates.
   For an even number of dates the median is the earlier middle date.
3. **Series** lists each registered ID. Select a detail row to reach its
   series. Check the point count for gaps and compare the last stored and
   last usable dates for excluded observations.
4. **Method** explains the scoring. On any table, click a column heading to
   sort, filter by economy or text, and use **Export visible CSV** to save
   only the filtered rows. Reset clears filters and restores the default order.

## Generate CSVs only

```sh
.venv/bin/python -m src.coverage_report
```

This writes `output/coverage/Ranking.csv`,
`output/coverage/Detail.csv` and `output/coverage/Series.csv`.
It leaves the HTML at its previous snapshot. Run the dashboard command
instead when all four files should agree.

Both commands accept the same options. The default input and output paths
are relative to the repository. Explicit relative paths use the working directory.

```sh
.venv/bin/python -m src.coverage_dashboard \
  --database data/metadata.duckdb \
  --as-of 2026-12-12 \
  --output /tmp/conduit-coverage
```

The cutoff defaults to the local calendar date. A fixed cutoff applies to
the observations currently stored, including any later revisions. It cannot
reconstruct the database as it existed on that day. To reproduce a specific
ranking, retain the same database snapshot, cutoff, mapping and scoring code.

## How the score works

[coverage_report.py](src/coverage_report.py) joins each metadata table to
its own observation table by ID. A numeric value or a complete interest-rate
range counts as one point in the **Points** column. Last stored is the
latest such date before applying any cutoff. First usable, last usable and
point count exclude future dates and years beyond the provider's
`latest_actual_year` when available. Missing periods are never filled.

Each category gets up to 100 points. Breadth uses usable IDs, including
separate variants of a concept. The other three components are averages
over usable IDs. A registered ID without eligible points stays in Series
but contributes nothing to these calculations.

| Component | Maximum | Rule |
| --- | ---: | --- |
| Breadth | 35 | 35 × usable count / largest national usable count in that category, capped at 35 |
| History | 25 | 1.25 points per year between first and last usable dates, capped at 20 years. A year is 365.2425 days |
| Frequency | 15 | Use the declared frequency in the table below |
| Freshness | 25 | Full credit through one window, declining linearly to zero at three windows |

| Frequency | Points | Freshness window in days |
| --- | ---: | ---: |
| Daily | 15 | 7 |
| Auction | 12 | 35 |
| Monthly | 12 | 75 |
| Quarterly | 9 | 180 |
| Semiannual | 6 | 365 |
| Annual | 4 | 730 |

Freshness measures the age of the reference period. Publication dates can
differ. History measures elapsed span and can include gaps. Scores favor
frequent observations and depend on which other economies are in the registry.

Component scores round to two decimals and category scores to one. The
total sums 16 equally weighted categories, including zeros for empty
categories. The mean is the total divided by 16. Ties sort alphabetically.
The shared geography vocabulary resolves both U2 and XM to the unranked Euro area. If only the region has data in
a category, its own count supplies the breadth target.

## Map concepts to categories

Run [concept_categories.py](src/concept_categories.py) from the project root
to export `output/coverage/ConceptCategories.csv`.

```sh
.venv/bin/python -m src.concept_categories
```

The CSV lists each concept or selection, its coverage category, its catalog
and the registered series count across all economies. Counts include IDs
without usable observations. Configured general concepts with no registrations
appear with zero. The export reads only metadata and accepts `--database`
and `--output` (a directory). Rerun it separately after registry changes.

General concepts use [coverage_categories.json](config/coverage_categories.json).
Bond and rate tables have no concept column. The script uses the dashboard's
selection labels and assigns them to Government yields and Interest rates
respectively. An unmapped general concept stops the export before replacement.

For one general concept or alias, use the CLI or Python without opening DuckDB.

```sh
.venv/bin/python -m src.concept_categories "consumer price index"
```

```python
from src.concept_categories import category_for

assert category_for("GDP") == "National accounts"
assert category_for("CPI") == "Prices"
```

## Maintain and verify

- [coverage_categories.json](config/coverage_categories.json) maps each
  general concept by exact name. Add new concepts once, under the appropriate
  heading. The empty lists for Interest rates and Government yields reserve
  the categories populated by the specialized catalogs. The order of keys
  sets the order of score columns.
- For a missing concept, inspect the saved record and correct its metadata
  through the registry workflow. For a new specialized geography or frequency,
  review [geography aliases](config/harmonization.py) or `FREQUENCY` in the report module. Validation stops before
  publication on unknown mappings. A locked database may require waiting for
  a writer to close its connection.
- [coverage_dashboard.py](src/coverage_dashboard.py) embeds the three tables
  into [coverage_template.html](src/coverage_template.html). Change the
  template for presentation edits. When changing columns or scoring, check
  the template's drill-down logic, method text and this guide together.

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_coverage.py'
.venv/bin/python -m unittest discover -s tests
```

For a manual check, compare each economy's registered count with its Series
row count. Sum its Detail scores to match the Ranking total. Confirm the
same selection in the HTML and CSVs from one dashboard run.
