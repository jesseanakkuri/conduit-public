"""Statistics Denmark StatBank API catalogue and single time series."""

import json
import re
from urllib.parse import quote

import requests

from .pxweb import period_date

from config.url_path import STATBANK_DK_API_URL as BASE



def _get(path, params=None):
    response = requests.get(f"{BASE}/{path}", params={"lang": "en", "format": "JSON", **(params or {})}, timeout=60)
    response.raise_for_status()
    return response.json()


def search_tables(query, limit=10):
    """Search the English table catalogue; results are tables, not series."""
    rows = _get("tables")
    if not isinstance(rows, list):
        raise ValueError("Unexpected StatBank catalogue response")
    query = query.casefold()
    return [row for row in rows if query in (row.get("text", "") + " " + row.get("id", "")).casefold()][:limit]


def get_metadata(table_id):
    if not isinstance(table_id, str) or not re.fullmatch(r"[A-Za-z0-9]+", table_id):
        raise ValueError("Invalid StatBank table ID")
    return _get("tableinfo/" + quote(table_id, safe=""))


def get_data(table_id, selections, output_format="JSONSTAT"):
    """Query data with variable IDs mapped to codes or lists of codes."""
    get_table = table_id if isinstance(table_id, str) else ""
    if not re.fullmatch(r"[A-Za-z0-9]+", get_table):
        raise ValueError("Invalid StatBank table ID")
    variables = [{"code": key, "values": value if isinstance(value, list) else [value]}
                 for key, value in selections.items()]
    response = requests.post(f"{BASE}/data", json={"table": table_id, "lang": "en",
                             "format": output_format, "variables": variables}, timeout=60)
    response.raise_for_status()
    return response.json() if output_format.upper() == "JSONSTAT" else response.text


def selection(table_id, dimensions):
    meta = get_metadata(table_id)
    variables = meta["variables"]
    times = [v for v in variables if v.get("time")]
    non_time = [v for v in variables if not v.get("time")]
    if len(times) != 1 or not isinstance(dimensions, dict) or set(dimensions) != {v["id"] for v in non_time}:
        raise ValueError("Select one code for every non-time StatBank dimension")
    labels = []
    for variable in non_time:
        code = dimensions[variable["id"]]
        found = next((v for v in variable["values"] if isinstance(code, str) and v["id"] == code), None)
        if found is None:
            raise ValueError(f"Unknown code {code!r} for {variable['id']}")
        labels.append(found.get("text", code))
    return " · ".join([meta.get("text", table_id), *labels]), meta, times[0]["id"]


def get_timeseries(table_id, dimensions):
    _, _, time_id = selection(table_id, dimensions)
    payload = get_data(table_id, {**dimensions, time_id: "*"})
    dataset = payload.get("dataset", payload)
    dim = dataset["dimension"]
    ids = dataset.get("id", dim.get("id"))
    sizes = dataset.get("size", dim.get("size"))
    roles = dataset.get("role", dim.get("role", {}))
    times = roles.get("time", [])
    if not isinstance(ids, list) or not isinstance(sizes, list) or len(ids) != len(sizes) or len(times) != 1:
        raise ValueError("Unexpected StatBank JSON-stat dimensions")
    time = times[0]
    if time.casefold() != time_id.casefold():
        raise ValueError("Unexpected StatBank time dimension")
    if not set(dimensions).issubset(ids) or time not in ids:
        raise ValueError("StatBank response is missing dimensions")
    for key, size in zip(ids, sizes, strict=True):
        index = dim[key]["category"]["index"]
        if len(index) != size or (key != time and size != 1):
            raise ValueError("StatBank response contains multiple series")
        if key in dimensions and dimensions[key] not in index:
            raise ValueError("StatBank response does not match the selected series")
    index = dim[time]["category"]["index"]
    periods = sorted(index, key=index.get) if isinstance(index, dict) else index
    values = dataset["value"]
    if not isinstance(values, (list, dict)) or (isinstance(values, list) and len(values) != len(periods)):
        raise ValueError("Unexpected StatBank observation count")
    rows, seen, frequencies = [], set(), set()
    for i, period in enumerate(periods):
        day = period_date(period)
        frequency = "annual" if len(period) == 4 else "quarterly" if re.search(r"[KQ]", period) else "monthly"
        frequencies.add(frequency)
        if day in seen:
            raise ValueError("Duplicate StatBank period")
        seen.add(day)
        value = values.get(str(i)) if isinstance(values, dict) else values[i]
        rows.append((day, value))
    if len(frequencies) > 1:
        raise ValueError("StatBank series contains mixed frequencies")
    return rows


def identifier(table_id, dimensions):
    return table_id + ":" + json.dumps(dimensions, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
