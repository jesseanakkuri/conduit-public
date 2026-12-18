"""Look up a general concept or export the coverage dashboard's full category map."""
import argparse
import csv
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from config.harmonization import resolve_fields
from src.coverage_report import CATALOGS, CATEGORIES, DATABASE, OUTPUT, classification


def category_for(concept):
    """Look up a canonical general concept or a harmonization alias without DuckDB."""
    canonical = resolve_fields({"concept": concept})["concept"]
    _, mapping = classification()
    if canonical not in mapping:
        raise ValueError(f"Classify {canonical!r} in {CATEGORIES}")
    return mapping[canonical]


def mapping_rows(db):
    """Count registrations per dashboard label, retaining unused configured concepts."""
    categories, mapping = classification()
    rows = []
    for catalog, _, label, fixed_category in CATALOGS:
        counts = dict(db.execute(f"""
            SELECT {label} AS selection, count(*) FROM {catalog}_metadata GROUP BY 1
        """).fetchall())
        if None in counts:
            raise ValueError(f"Missing concept or selection in {catalog}_metadata")
        if fixed_category is None:
            unknown = sorted(counts.keys() - mapping.keys())
            if unknown:
                raise ValueError(f"Classify {unknown!r} in {CATEGORIES}")
            for concept, category in mapping.items():
                rows.append((concept, category, catalog, counts.get(concept, 0)))
        else:
            # Specialized catalogs classify by table. Their display labels are not concepts.
            for selection, count in counts.items():
                rows.append((selection, fixed_category, catalog, count))
    return sorted(rows, key=lambda row: (categories.index(row[1]), row[0].casefold()))


def export_mapping(database=DATABASE, output=OUTPUT):
    with duckdb.connect(str(database), read_only=True) as db:
        db.begin()
        rows = mapping_rows(db)
        db.commit()
    output.mkdir(parents=True, exist_ok=True)
    target = output / "ConceptCategories.csv"
    with TemporaryDirectory(dir=output) as folder:
        staged = Path(folder) / target.name
        with staged.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["Concept or selection", "Category", "Catalog", "Registered series"])
            writer.writerows(rows)
        staged.replace(target)
    return target, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("concept", nargs="?", help="Look up a general concept or alias instead of exporting")
    parser.add_argument("--database", type=Path, default=DATABASE, help="Existing DuckDB registry")
    parser.add_argument("--output", type=Path, default=OUTPUT, help="CSV destination directory")
    args = parser.parse_args()
    try:
        if args.concept is not None:
            print(category_for(args.concept))
            return
        path, rows = export_mapping(args.database, args.output)
    except (ValueError, OSError, duckdb.Error) as error:
        parser.error(str(error))
    print(f"{len(rows)} labels across {len({r[1] for r in rows})} categories, "
          f"{sum(r[3] for r in rows):,} registrations. Saved {path}")


if __name__ == "__main__":
    main()
