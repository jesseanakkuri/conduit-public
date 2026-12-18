"""DuckDB registry for series definitions and their latest download summaries."""

import json
from pathlib import Path

import duckdb

from config.harmonization import CATALOG_FIELDS, resolve_fields
from src.bonds import SCHEMA as BOND_SCHEMA
from src.interest_rates import SCHEMA as INTEREST_RATE_SCHEMA
from src.connection.series import download

DATABASE = Path(__file__).resolve().parents[1] / "data" / "metadata.duckdb"

SCHEMA = """
CREATE TABLE IF NOT EXISTS series_metadata (
    series_id VARCHAR PRIMARY KEY,
    provider VARCHAR NOT NULL,
    name_from_provider VARCHAR NOT NULL,
    concept VARCHAR,
    geography VARCHAR,
    seasonal_adjustment VARCHAR,
    unit VARCHAR,
    scalar_unit BIGINT CHECK (scalar_unit > 0),
    frequency VARCHAR,
    identifier_to_api JSON NOT NULL,
    last_downloaded TIMESTAMPTZ,
    last_date DATE,
    last_value DOUBLE,
    price_basis VARCHAR,
    stock_flow VARCHAR,
    measure_type VARCHAR,
    annualization VARCHAR,
    reference_period VARCHAR,
    metadata_evidence JSON NOT NULL
)
"""

DESCRIPTORS = set(CATALOG_FIELDS["series"]) - {"provider"}


def open_registry(path=DATABASE):
    connection = duckdb.connect(str(path))
    # Older registries hard-coded two vocabularies in SQL CHECK constraints.
    legacy = connection.execute("""
        SELECT count(*) FROM duckdb_constraints()
        WHERE table_name = 'series_metadata' AND schema_name = current_schema()
          AND constraint_type = 'CHECK' AND list_contains(constraint_column_names, 'price_basis')
    """).fetchone()[0]
    if legacy:
        connection.begin()
        try:
            connection.execute("ALTER TABLE series_metadata RENAME TO series_metadata_legacy")
            connection.execute(SCHEMA)
            connection.execute("INSERT INTO series_metadata BY NAME SELECT * FROM series_metadata_legacy")
            connection.execute("DROP TABLE series_metadata_legacy")
            connection.commit()
        except Exception:
            connection.rollback()
            connection.close()
            raise
    else:
        connection.execute(SCHEMA)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS observations (
            series_id VARCHAR NOT NULL REFERENCES series_metadata(series_id),
            date DATE NOT NULL,
            value DOUBLE,
            PRIMARY KEY (series_id, date)
        )
    """)
    connection.execute(BOND_SCHEMA)
    connection.execute(INTEREST_RATE_SCHEMA)
    return connection


def register(connection, metadata, *, descriptors=None, rationale=None):
    """Insert a provider metadata snapshot once. Existing curated records are preserved."""
    params = dict(metadata["identifier_to_api"])
    agency = resolve_fields({"provider": params["agency"]})["provider"]
    params["agency"] = agency
    native_id = metadata["series_id"]
    if agency == "estat":
        native_id = ":".join(params[k] for k in ("indicator_code", "cycle", "regionalrank", "seasonal"))
    series_id = f"{agency}:{native_id}"
    if connection.execute("SELECT 1 FROM series_metadata WHERE series_id = ?", [series_id]).fetchone():
        return series_id
    fields = {key: metadata.get(key) for key in DESCRIPTORS}
    adjustment = fields["seasonal_adjustment"]
    if adjustment and fields["annualization"] is None and "annual rate" in adjustment.casefold():
        fields["annualization"] = adjustment

    overrides = descriptors or {}
    if overrides.keys() - DESCRIPTORS:
        raise ValueError(f"Unknown descriptors: {overrides.keys() - DESCRIPTORS}")
    fields.update(overrides)
    fields = resolve_fields(fields)
    fields.update(series_id=series_id, provider=agency, name_from_provider=metadata["name_from_provider"],
                  identifier_to_api=json.dumps(params), last_downloaded=metadata.get("last_downloaded"),
                  last_date=metadata.get("last_date"), last_value=metadata.get("last_value"),
                  metadata_evidence=json.dumps({"provider": metadata["evidence"], "rationale": rationale,
                                                "descriptors_supplied": overrides}))
    columns = ", ".join(fields)
    placeholders = ", ".join("?" for _ in fields)
    connection.execute(f"INSERT INTO series_metadata ({columns}) VALUES ({placeholders}) "
                       "ON CONFLICT (series_id) DO NOTHING", list(fields.values()))
    return series_id


def update_descriptors(connection, series_id, descriptors, *, rationale=None):
    """Validate a partial metadata edit and preserve the evidence for it."""
    if descriptors.keys() - DESCRIPTORS:
        raise ValueError(f"Unknown descriptors: {descriptors.keys() - DESCRIPTORS}")
    values = resolve_fields(descriptors)
    connection.begin()
    try:
        record = get_record(connection, series_id)
        evidence = record["metadata_evidence"]
        evidence.setdefault("descriptor_updates", []).append(
            {"supplied": descriptors, "resolved": values, "rationale": rationale}
        )
        values["metadata_evidence"] = json.dumps(evidence)
        assignments = ", ".join(f"{key} = ?" for key in values)
        connection.execute(f"UPDATE series_metadata SET {assignments} WHERE series_id = ?",
                           [*values.values(), series_id])
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def get_record(connection, series_id):
    cursor = connection.execute("SELECT * FROM series_metadata WHERE series_id = ?", [series_id])
    row = cursor.fetchone()
    if row is None:
        raise KeyError(series_id)
    record = dict(zip([column[0] for column in cursor.description], row, strict=True))
    for key in ("identifier_to_api", "metadata_evidence"):
        record[key] = json.loads(record[key])
    for key in ("last_date", "last_downloaded"):
        if record[key] is not None:
            record[key] = record[key].isoformat()
    return record


def refresh(connection, series_id):
    """Download observations and save them and the metadata summary atomically."""
    record = get_record(connection, series_id)
    result = download(**record["identifier_to_api"])
    return store_download(connection, series_id, result)


def store_download(connection, series_id, result):
    """Store a completed download only for its matching registry definition."""
    record = get_record(connection, series_id)
    if result["parameters"] != record["identifier_to_api"]:
        raise ValueError("Download parameters must match the registered series")
    observations = result["observations"]
    dates = [row["date"] for row in observations]
    if len(dates) != len(set(dates)):
        raise ValueError("Download contains duplicate observation dates")

    connection.begin()
    try:
        current = get_record(connection, series_id)
        if current["last_downloaded"] and current["last_downloaded"] > result["downloaded_at"]:
            connection.rollback()
            return current
        if observations:
            connection.execute("""
                INSERT INTO observations (series_id, date, value)
                SELECT ?, unnest(?::VARCHAR[])::DATE, unnest(?::DOUBLE[])
                ON CONFLICT (series_id, date) DO UPDATE SET value = excluded.value
            """, [series_id, dates, [row["value"] for row in observations]])
        latest = connection.execute("""
            SELECT date, value FROM observations WHERE series_id = ? AND value IS NOT NULL ORDER BY date DESC LIMIT 1
        """, [series_id]).fetchone()
        connection.execute("""
            UPDATE series_metadata SET last_downloaded = ?, last_date = ?, last_value = ?
            WHERE series_id = ?
        """, [result["downloaded_at"], latest[0] if latest else None,
              latest[1] if latest else None, series_id])
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return get_record(connection, series_id)
