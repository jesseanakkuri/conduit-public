"""Build a separate direct-source comparison registry, never the live snapshot."""

import argparse
import csv
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from src import bonds, database, interest_rates
from src.connection import us_direct as us
from src.connection.series import get_metadata, normalize_download


def mapping():
    for old, spec in us.ROUTES.items():
        if spec["agency"] == "bis":
            yield old, spec["key"], database, "observations"
        elif "fields" in spec:
            yield old, spec["agency"] + ":" + spec["key"], database, "observations"
        elif spec["feed"] == "Fed H15":
            yield old, old.replace(".fred.", ".fed."), bonds, "bond_observation"
        else:
            yield (
                old,
                old.replace(".fred.", ".fed."),
                interest_rates,
                "interest_rate_observation",
            )


def history(db, table, key):
    return dict(
        db.execute(
            f"SELECT date,value FROM {table} WHERE series_id=? AND value IS NOT NULL",
            [key],
        ).fetchall()
    )


def stage(source, target, cache):
    definitions = {
        m["series_id"]: m
        for cat in (bonds, interest_rates)
        for m in cat.direct_definitions()
    }
    for old, new, cat, table in mapping():
        spec = us.ROUTES[old]
        baseline = history(source, table, old)
        if not baseline:
            raise ValueError(f"Missing baseline for {old}")
        if spec["agency"] == "bis":
            record = database.get_record(source, new)
            if record["identifier_to_api"]["agency"] != "bis":
                raise ValueError("Expected an independent BIS series")
            columns = list(record)
            values = source.execute(
                "SELECT * FROM series_metadata WHERE series_id=?", [new]
            ).fetchone()
            target.execute(
                f"INSERT INTO series_metadata ({','.join(columns)}) VALUES ({','.join('?' for _ in values)})",
                values,
            )
            points = source.execute(
                "SELECT series_id,date,value FROM observations WHERE series_id=?", [new]
            ).fetchall()
            target.executemany(
                "INSERT INTO observations (series_id,date,value) VALUES (?,?,?)", points
            )
        elif cat is database:
            args = {"key": spec["key"]}
            agency = spec["agency"]
            meta = get_metadata(agency, **args)
            if cat.register(target, meta) != new:
                raise ValueError("Unexpected canonical ID")
            rows = us.observations(agency, cache=cache, **args)
            cat.store_download(target, new, normalize_download(agency, args, rows))
        else:
            cat.register(target, definitions[new])
            cat.refresh(target, new, cache=cache)
        data = history(target, table, new)
        missing = baseline.keys() - data.keys()
        if missing:
            raise ValueError(
                f"{old} missing {len(missing)} dates starting at {min(missing)}"
            )
        differences = sum(
            abs(data[d] - v) > max(1e-6, 1e-8 * max(abs(data[d]), abs(v)))
            for d, v in baseline.items()
        )
        yield (
            old,
            new,
            len(baseline),
            len(data),
            differences,
            "review" if differences or spec["review"] != "match" else "match",
        )


def build(source, destination, cache=None, resume=None):
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        path = Path(tmp) / "build"
        path.mkdir()
        cache = {} if cache is None else cache
        if "BLS" not in cache:
            cache["BLS"] = us.release("BLS", resume=resume)
        with (
            duckdb.connect(str(source), read_only=True) as original,
            database.open_registry(path / "metadata.duckdb") as db,
        ):
            report = list(stage(original, db, cache))
            if len(report) != 62 or len({r[1] for r in report}) != 62:
                raise ValueError("Incomplete phase 1 mapping")
            db.execute("CHECKPOINT")
        with (path / "comparison.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                ["legacy", "direct", "baseline", "direct_count", "different", "status"]
            )
            writer.writerows(report)
        os.rename(path, destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=database.DATABASE)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume-bls", type=Path)
    args = parser.parse_args()
    build(args.source, args.output, resume=args.resume_bls)
