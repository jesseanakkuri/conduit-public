"""Audit or migrate existing catalog descriptors without replaying provider requests."""
import argparse
from collections import Counter
from pathlib import Path

import duckdb

from config.harmonization import CATALOG_FIELDS, harmonize_metadata

DATABASE = Path(__file__).resolve().parents[1] / "data/metadata.duckdb"


def harmonize_registry(db, *, apply=False):
    """Validate all three catalogs before applying any changes in one transaction."""
    counts = {}
    updates = []
    db.begin()
    try:
        for catalog, fields in CATALOG_FIELDS.items():
            table = catalog + "_metadata"
            rows = db.execute(f"SELECT series_id, {', '.join(fields)} FROM {table}").fetchall()
            changed = 0
            columns = Counter()
            for sid, *values in rows:
                original = dict(zip(fields, values, strict=True))
                try:
                    canonical = harmonize_metadata(catalog, original)
                except ValueError as error:
                    raise ValueError(f"{table} {sid}: {error}") from error
                delta = [k for k in fields if original[k] != canonical[k]]
                if delta:
                    changed += 1
                    columns.update(delta)
                    assignments = ", ".join(f"{k} = ?" for k in delta)
                    updates.append((f"UPDATE {table} SET {assignments} WHERE series_id = ?",
                                    [*[canonical[k] for k in delta], sid]))
            counts[table] = (len(rows), changed, dict(columns))
        if apply:
            for sql, params in updates:
                db.execute(sql, params)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--apply", action="store_true", help="Commit changes (default: read-only audit)")
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error(f"Missing registry: {args.database}")
    try:
        with duckdb.connect(str(args.database), read_only=not args.apply) as db:
            counts = harmonize_registry(db, apply=args.apply)
    except (duckdb.Error, ValueError) as error:
        parser.error(str(error))
    for table, (total, changed, columns) in counts.items():
        print(f"{table}: {changed}/{total} {'updated' if args.apply else 'would change'} {columns}")


if __name__ == "__main__":
    main()
