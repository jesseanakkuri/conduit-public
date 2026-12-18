"""Read the three Conduit catalogs and score coverage without modifying DuckDB."""
import argparse
import csv
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from statistics import mean, median, median_low
from tempfile import TemporaryDirectory
from typing import NamedTuple

import duckdb

from config.harmonization import resolve_fields

ROOT = Path(__file__).resolve().parents[1]
DATABASE = ROOT / "data/metadata.duckdb"
OUTPUT = ROOT / "output/coverage"
CATEGORIES = ROOT / "config/coverage_categories.json"
REGION = "Euro area"
# Frequency points and days of full freshness credit.
FREQUENCY = {
    "daily": (15, 7), "auction": (12, 35), "monthly": (12, 75),
    "quarterly": (9, 180), "semiannual": (6, 365), "annual": (4, 730),
}
CATALOGS = [
    ("series", "observations", "concept", None),
    ("bond", "bond_observation", "collection || ' / ' || yield_type || ' / ' || tenor",
     "Government yields"),
    ("interest_rate", "interest_rate_observation", "collection || ' / ' || benchmark",
     "Interest rates"),
]


class Series(NamedTuple):
    economy: str
    category: str
    selection: str
    frequency: str
    first: date | None
    last: date | None
    years: float | None
    points: int
    stored: date | None
    actual_year: int | None
    provider: str
    series_id: str
    history: float
    periodicity: int
    freshness: float


def classification():
    groups = json.loads(CATEGORIES.read_text(encoding="utf-8"))
    mapping = {}
    for category, concepts in groups.items():
        for concept in concepts:
            if concept in mapping:
                raise ValueError(f"Duplicate concept in {CATEGORIES}: {concept}")
            mapping[concept] = category
    for *_, category in CATALOGS:
        if category and category not in groups:
            raise ValueError(f"Missing catalog category: {category}")
    return list(groups), mapping


def fetch_series(db, as_of, mapping):
    """Aggregate in SQL so only one row per registered definition enters Python."""
    for catalog, table, label, category in CATALOGS:
        valid = "value IS NOT NULL"
        if catalog == "interest_rate":
            valid += " OR (lower_bound IS NOT NULL AND upper_bound IS NOT NULL)"
        cutoff = ("CAST(metadata_evidence->>'$.provider.latest_actual_year' AS INTEGER)"
                  if catalog == "series" else "NULL::INTEGER")
        # Keep the raw endpoint for auditing projections. A left join retains empty IDs.
        sql = f"""
            WITH meta AS (
                SELECT series_id, geography, {label} AS item, frequency, provider,
                       {cutoff} AS actual_year FROM {catalog}_metadata
            ), obs AS (
                SELECT series_id, date FROM {table} WHERE {valid}
            ), periods AS (
                SELECT *, CASE WHEN date <= ? AND year(date) <= coalesce(actual_year, 9999)
                               THEN date END AS usable
                FROM meta LEFT JOIN obs USING (series_id)
            )
            SELECT geography, item, frequency, provider, series_id, min(usable),
                   max(usable), count(usable), max(date), actual_year
            FROM periods GROUP BY ALL ORDER BY series_id
        """
        for area, item, freq, provider, sid, first, last, n, raw, year in db.execute(sql, [as_of]).fetchall():
            if not area:
                raise ValueError(f"Check geography {area!r} for {sid}")
            if not category and item not in mapping:
                raise ValueError(f"Classify {item!r} for {sid} in {CATEGORIES}")
            if freq not in FREQUENCY:
                raise ValueError(f"Check frequency {freq!r} for {sid} in FREQUENCY")
            points, window = FREQUENCY[freq]
            span = (last - first).days / 365.2425 if n else 0
            age = (as_of - last).days / window if n else 3
            yield Series(
                resolve_fields({"geography": area})["geography"], category or mapping[item], item, freq,
                first, last, round(span, 2) if n else None, n, raw, year, provider, sid,
                round(min(25, span * 1.25), 3) if n else 0, points if n else 0,
                round(25 * max(0, min(1, (3 - age) / 2)), 3) if n else 0,
            )


def category_row(area, category, records, target):
    usable = [r for r in records if r.points]
    n = len(usable)
    # When only the regional aggregate has data, use its own count as a fallback.
    breadth = round(35 * min(1, n / target), 2) if target else 0
    components = [breadth] + [
        round(mean(getattr(r, field) for r in usable), 2) if n else 0
        for field in ("history", "periodicity", "freshness")
    ]
    spans = [r.years for r in usable]
    ends = [r.last for r in usable]
    return [
        area, category, round(sum(components), 1), len(records), n,
        round(median(spans), 2) if n else None, min(spans, default=None), max(spans, default=None),
        min((r.first for r in usable), default=None), min(ends, default=None),
        median_low(ends) if n else None, max(ends, default=None),
        *[sum(r.frequency == f for r in usable) for f in FREQUENCY], target, *components,
    ]


def build_report(db, as_of):
    categories, mapping = classification()
    cells = defaultdict(list)
    for row in fetch_series(db, as_of, mapping):
        cells[row.economy, row.category].append(row)
    if not cells:
        raise ValueError("Registry has no series definitions")
    areas = {area for area, _ in cells}
    countries = areas - {REGION}
    detail = {}
    for category in categories:
        counts = {a: sum(bool(r.points) for r in cells[a, category]) for a in areas}
        target = max((counts[a] for a in countries), default=0) or counts.get(REGION, 0)
        for area in areas:
            detail[area, category] = category_row(area, category, cells[area, category], target)

    ranking = []
    for area in areas:
        rows = [detail[area, c] for c in categories]
        scores = [r[2] for r in rows]
        ranking.append([area, round(sum(scores), 1), round(mean(scores), 2),
                        sum(r[3] for r in rows), sum(r[4] for r in rows),
                        sum(r[4] > 0 for r in rows), *scores])
    ranking.sort(key=lambda r: (r[0] == REGION, -r[1], r[0]))
    ordered = [(r[0], c) for r in ranking for c in categories]
    for rank, row in enumerate(ranking, 1):
        row.insert(0, "—" if row[0] == REGION else rank)
    return {
        "Ranking": [
            ["Rank", "Economy", f"Total / {100 * len(categories)}", "Mean / 100",
             "Registered", "Usable", "Categories", *categories], *ranking,
        ],
        "Detail": [
            ["Economy", "Category", "Score", "Registered", "Usable", "Median years",
             "Min years", "Max years", "Earliest start", "Oldest endpoint", "Median endpoint",
             "Latest endpoint", *FREQUENCY, "Count target", "Breadth / 35", "History / 25",
             "Frequency / 15", "Freshness / 25"],
            *[detail[key] for key in ordered],
        ],
        "Series": [
            ["Economy", "Category", "Concept or selection", "Frequency", "First usable",
             "Last usable", "Years", "Points", "Last stored", "IMF actual year", "Provider",
             "Series ID", "History / 25", "Frequency / 15", "Freshness / 25"],
            *[r for key in ordered for r in cells[key]],
        ],
    }


def generate(database, output, as_of, render=None):
    with duckdb.connect(str(database), read_only=True) as db:
        db.begin()
        tables = build_report(db, as_of)
        db.commit()
    output.mkdir(parents=True, exist_ok=True)
    # Finish rendering and writing before replacing any published file. HTML goes last.
    with TemporaryDirectory(dir=output) as tmp:
        files = []
        for name, rows in tables.items():
            path = Path(tmp) / f"{name}.csv"
            with path.open("w", newline="", encoding="utf-8-sig") as stream:
                csv.writer(stream).writerows(rows)
            files.append(path)
        if render:
            path = Path(tmp) / "Coverage.html"
            path.write_text(render(tables, as_of, database), encoding="utf-8")
            files.append(path)
        for path in files:
            path.replace(output / path.name)
    return tables


def main(render=None):
    parser = argparse.ArgumentParser(description="Rebuild coverage CSVs from local DuckDB"
                                     + (" and update Coverage.html" if render else ""))
    parser.add_argument("--database", type=Path, default=DATABASE, help="Existing registry (read-only)")
    parser.add_argument("--output", type=Path, default=OUTPUT, help="Destination directory")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today(), metavar="YYYY-MM-DD",
                        help="Observation cutoff and scoring date (default: local today)")
    args = parser.parse_args()
    try:
        tables = generate(args.database, args.output, args.as_of, render)
    except (ValueError, OSError, duckdb.Error) as error:
        parser.error(str(error))
    print(f"{args.as_of}: {len(tables['Series']) - 1:,} series. CSVs in {args.output.resolve()}")
    if render:
        print((args.output / "Coverage.html").resolve().as_uri())


if __name__ == "__main__":
    main()
