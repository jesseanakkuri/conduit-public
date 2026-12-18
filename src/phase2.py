"""Build a separate direct-source comparison registry, never the live snapshot."""

import argparse
import csv
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from src import database, interest_rates
from src.connection import publishers
from src.connection.series import get_metadata, normalize_download
from src.phase1 import history


def stage(source, target, cache):
    definitions = {m["series_id"]: m for m in interest_rates.phase2_definitions()}
    for old, spec in publishers.ROUTES.items():
        agency = spec.get("agency")
        table = "interest_rate_observation" if agency == "nyfed" else "observations"
        baseline = history(source, table, old)
        if not baseline:
            raise ValueError(f"Missing baseline for {old}")
        if spec["review"] == "hold":
            yield old, "", len(baseline), 0, None, "hold"
            continue
        if agency == "nyfed":
            new = old.replace(".fred.", ".nyfed.")
            interest_rates.register(target, definitions[new])
            interest_rates.refresh(target, new, cache=cache)
        else:
            args = {"publisher_key": spec["key"]}
            new = database.register(target, get_metadata(agency, **args))
            rows = publishers.observations(agency, cache=cache, **args)
            database.store_download(target, new, normalize_download(agency, args, rows))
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
            "successor"
            if spec["review"] == "successor"
            else "review"
            if differences or spec["review"] != "match"
            else "match",
        )


def build(source, destination, cache=None):
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        path = Path(tmp) / "build"
        path.mkdir()
        cache = {} if cache is None else cache
        with (
            duckdb.connect(str(source), read_only=True) as original,
            database.open_registry(path / "metadata.duckdb") as db,
        ):
            report = list(stage(original, db, cache))
            if len(report) != 39 or len({r[1] for r in report if r[1]}) != 36:
                raise ValueError("Incomplete phase 2 mapping")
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
    args = parser.parse_args()
    build(args.source, args.output)
