"""German GENESIS time-series catalogue, metadata, and data."""

import csv
import io
import os
import re
from datetime import date
from pathlib import Path

import requests
from dotenv import load_dotenv

from config.url_path import DESTATIS_API_URL


def _request(endpoint, **params):
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    token = os.getenv("DESTATIS_API_TOKEN")
    if not token:
        raise RuntimeError("Set DESTATIS_API_TOKEN in .env or the environment")
    try:
        response = requests.post(f"{DESTATIS_API_URL}/{endpoint}",
                                 headers={"username": token},
                                 data={"language": "en", **params}, timeout=60)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError(f"Destatis {endpoint} request failed") from exc
    payload = response.json()
    status = payload.get("Status", {})
    if status.get("Type", "").casefold() in ("error", "fehler") or status.get("Code") not in (0, 22):
        raise ValueError(f"Destatis {endpoint} failed: {status.get('Content', 'unknown error')}")
    return payload


def search_timeseries(query, limit=10):
    if re.fullmatch(r"[0-9][A-Za-z0-9*]*", query):
        return list_timeseries(query, limit)
    result = _request("find/find", term=query, category="time-series", pagelength=limit)
    direct = result.get("Timeseries") or []
    if direct:
        return direct

    # GENESIS may find relevant statistics even when its time-series search is empty.
    statistics = _request("find/find", term=query, category="statistics", pagelength=100)
    matches = []
    words = query.casefold().split()
    for statistic in statistics.get("Statistics") or []:
        result = _request("catalogue/timeseries2statistic", name=statistic["Code"],
                          selection="*", area="all", pagelength=25000)
        rows = result.get("List") or []
        if len(rows) == 25000:
            raise ValueError(f"Destatis series catalogue for {statistic['Code']} exceeds the search limit")
        for row in rows:
            if all(word in row["Content"].casefold() for word in words):
                matches.append(row)
                if len(matches) == limit:
                    return matches
    return matches


def list_timeseries(selection="*", limit=100):
    return _request("catalogue/timeseries", selection=selection, area="all",
                    pagelength=limit).get("List") or []


def get_metadata(series_id):
    return _request("metadata/timeseries", name=series_id, area="all")["Object"]


def _period(text):
    text = text.strip()
    if re.fullmatch(r"\d{4}", text):
        return text + "-01-01"
    if re.fullmatch(r"\d{4}-\d{2}", text):
        return text + "-01"
    match = re.fullmatch(r"(\d{4})[- ]?Q([1-4])", text, re.I)
    if match:
        return f"{match[1]}-{1 + 3 * (int(match[2]) - 1):02}-01"
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def get_timeseries(series_id, filters=None, row_labels=None):
    allowed = {"contents", "regionalvariable", "regionalkey", *(
        f"classifying{kind}{i}" for kind in ("variable", "key") for i in range(1, 6))}
    filters = filters or {}
    if filters.keys() - allowed:
        raise ValueError("Unsupported Destatis series filter")
    content = _request("data/timeseries", name=series_id, area="all", **filters)["Object"]["Content"]
    rows = list(csv.reader(io.StringIO(content), delimiter=";"))
    for index, row in enumerate(rows):
        positions = [(i, _period(cell)) for i, cell in enumerate(row) if _period(cell)]
        if positions and index + 1 < len(rows):
            value_start = index + 1
            for following in rows[index + 1:index + 3]:
                months = "January February March April May June July August September October November December".split()
                if all(i < len(following) and following[i].strip() in months for i, _ in positions):
                    positions = [(i, f"{year[:4]}-{months.index(following[i].strip()) + 1:02}-01")
                                 for i, year in positions]
                    value_start = rows.index(following, index + 1) + 1
                    break
                quarter_cells = [
                    (i, re.fullmatch(r"(?:Quarter|Quartal)\s*([1-4])", following[i].strip(), re.I))
                    for i, _ in positions if i < len(following)
                ]
                if quarter_cells and all(match for _, match in quarter_cells):
                    positions = [(i, f"{year[:4]}-{1 + 3 * (int(match[1]) - 1):02}-01")
                                 for (i, year), (_, match) in zip(positions, quarter_cells, strict=True)]
                    value_start = rows.index(following, index + 1) + 1
                    break
            values = []
            for candidate in rows[value_start:]:
                if candidate and candidate[0].startswith(("____", "©", "created:")):
                    break
                if row_labels is not None and candidate[:positions[0][0]] != row_labels:
                    continue
                if any(candidate[i].strip() for i, _ in positions if i < len(candidate)):
                    values.append(candidate)
            if len(values) != 1:
                raise ValueError("Destatis result contains multiple series; select dimension filters")
            result = []
            for i, period in positions:
                raw = values[0][i].strip() if i < len(values[0]) else ""
                if raw in ("", "-", ".", "...", "/", "x", "X"):
                    value = None
                elif re.fullmatch(r"-?\d+(?:[.,]\d+)?", raw):
                    value = float(raw.replace(",", "."))
                else:
                    raise ValueError(f"Unsupported Destatis value {raw!r}")
                result.append((period, value))
            return result
    raise ValueError("Unsupported Destatis time-series table format")
