"""Publish a standalone DuckDB snapshot for read-only clients."""

from datetime import datetime, timezone
from pathlib import Path
import json
import shutil
from tempfile import TemporaryDirectory

import duckdb

from config.data_path import DEPLOYMENT_DIR
from src.database import DATABASE


def _exclude_empty_series(db):
    """Keep a whole history if it has any usable observation, including a rate range."""
    tables = {name for name, in db.execute("SHOW TABLES").fetchall()}
    for metadata, observations in (
        ("series_metadata", "observations"),
        ("bond_metadata", "bond_observation"),
        ("interest_rate_metadata", "interest_rate_observation"),
    ):
        if metadata not in tables and observations not in tables:
            continue
        usable = "value IS NOT NULL"
        if observations == "interest_rate_observation":
            usable += " OR (lower_bound IS NOT NULL AND upper_bound IS NOT NULL)"
        db.execute(f"""
            CREATE OR REPLACE TEMP TABLE excluded_ids AS
            SELECT series_id FROM {metadata}
            EXCEPT
            SELECT series_id FROM {observations} WHERE {usable}
        """)
        # Separate commits let DuckDB enforce the foreign key. Only staging is writable.
        for table in (observations, metadata):
            db.execute(f"DELETE FROM {table} WHERE series_id IN (SELECT series_id FROM excluded_ids)")


def deploy(source: Path = DATABASE, directory: Path = DEPLOYMENT_DIR) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    latest = directory / source.name
    if latest.exists() and not latest.is_symlink():
        raise FileExistsError(f"Refusing to replace a regular file at {latest}")

    with TemporaryDirectory(dir=directory) as staging:
        copy = Path(staging) / source.name
        # Hold DuckDB's shared lock throughout the physical copy.
        with duckdb.connect(str(source), read_only=True):
            if Path(f"{source}.wal").exists():
                raise RuntimeError("Close the writer and checkpoint the registry before deploying")
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            shutil.copyfile(source, copy)

        with duckdb.connect(str(copy)) as db:
            _exclude_empty_series(db)
            tables = {r[0] for r in db.execute("SHOW TABLES").fetchall()}
            holds = json.loads((Path(__file__).resolve().parents[1] / "config/deployment_holds.json").read_text())
            for table in ("observations", "series_metadata", "attribution"):
                if table in tables:
                    db.execute(f"DELETE FROM {table} WHERE series_id IN (SELECT unnest(?))", [list(holds)])
            # Private review tables must never be copied into a public catalog.
            db.execute("DROP TABLE IF EXISTS deployment_holds")
            db.execute("CHECKPOINT")

        with duckdb.connect(str(copy), read_only=True) as db:
            db.execute("SHOW TABLES").fetchall()

        snapshot = directory / f"{source.stem}-{stamp}{source.suffix}"
        copy.chmod(0o444)
        snapshot.hardlink_to(copy)
        link = Path(staging) / "latest"
        link.symlink_to(snapshot.name)
        link.replace(latest)
        return snapshot


def main():
    try:
        snapshot = deploy()
    except (OSError, RuntimeError, duckdb.Error) as error:
        raise SystemExit(f"Deployment failed: {error}") from error
    print(f"Published {snapshot} via {DEPLOYMENT_DIR / DATABASE.name}")


if __name__ == "__main__":
    main()
