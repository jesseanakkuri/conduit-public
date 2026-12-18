"""SECO quarterly national accounts, published as a CSV and metadata JSON."""

import csv
import io
from datetime import date

import requests

from config.url_path import SECO_GDP_URL

DIMENSIONS = ("structure", "type", "seas_adj")


def _request(extension):
    try:
        response = requests.get(f"{SECO_GDP_URL}.{extension}", timeout=90)
        response.raise_for_status()
        return response
    except requests.RequestException as exc:
        raise RuntimeError(f"SECO GDP {extension} request failed") from exc


def get_catalogue():
    metadata = _request("json").json()
    if not isinstance(metadata, dict) or not isinstance(metadata.get("labels"), dict):
        raise ValueError("Unexpected SECO metadata response")
    return metadata


def _rows():
    reader = csv.DictReader(io.StringIO(_request("csv").text.lstrip("\ufeff")))
    if not reader.fieldnames or not {*DIMENSIONS, "date", "value"} <= set(reader.fieldnames):
        raise ValueError("Unexpected SECO GDP CSV response")
    return reader


def _title(metadata, selection):
    try:
        return " · ".join(metadata["labels"][dim][selection[dim]]["en"] for dim in DIMENSIONS)
    except (KeyError, TypeError) as exc:
        raise ValueError(f"SECO metadata does not describe selection: {selection}") from exc


def search_timeseries(query, members=None):
    """Search English labels and codes for series that occur in the data file."""
    members = members or {}
    if members.keys() - set(DIMENSIONS):
        raise ValueError("SECO filters must use structure, type, and seas_adj")
    metadata = get_catalogue()
    combinations = set()
    for row in _rows():
        selection = tuple(row[d] for d in DIMENSIONS)
        if all(row[k] == v for k, v in members.items()):
            combinations.add(selection)
    words = query.casefold().split()
    for combination in sorted(combinations):
        selection = dict(zip(DIMENSIONS, combination, strict=True))
        title = _title(metadata, selection)
        searchable = (title + " " + " ".join(combination)).casefold()
        if all(word in searchable for word in words):
            yield title, selection


def get_timeseries(structure, type, seas_adj):
    """Return one uniquely identified quarterly series, rejecting duplicate dates."""
    selection = {"structure": structure, "type": type, "seas_adj": seas_adj}
    if any(not isinstance(v, str) or not v for v in selection.values()):
        raise ValueError("Provide all three SECO dimension codes")
    observations, seen = [], set()
    for row in _rows():
        if any(row[k] != v for k, v in selection.items()):
            continue
        try:
            period = date.fromisoformat(row["date"])
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Invalid SECO observation date: {row['date']!r}") from exc
        if period.day != 1 or period.month not in (1, 4, 7, 10):
            raise ValueError(f"SECO GDP observation is not quarterly: {period}")
        if period in seen:
            raise ValueError(f"Duplicate SECO observation: {period}")
        seen.add(period)
        observations.append((period.isoformat(), row["value"]))
    if not observations:
        raise ValueError(f"SECO series not found: {selection}")
    return observations


def metadata(structure, type, seas_adj):
    selection = {"structure": structure, "type": type, "seas_adj": seas_adj}
    info = get_catalogue()
    title = _title(info, selection)
    # Verify the complete combination exists, rather than accepting a Cartesian product.
    get_timeseries(**selection)
    return title, {"selection": selection, "labels": {d: info["labels"][d][selection[d]] for d in DIMENSIONS},
                   "unit": info.get("units", {}).get("type", {}).get(type),
                   "updated_utc": info.get("updated_utc"), "source_url": info.get("source_url")}
