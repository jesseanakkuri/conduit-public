"""Statistics Finland StatFin PxWeb v1 catalogue and single series."""

import json
import re
from urllib.parse import quote

import requests

from .pxweb import period_date

from config.url_path import STATFIN_API_URL as BASE



def _url(table_id):
    if not isinstance(table_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*\.px", table_id):
        raise ValueError("StatFin table ID must be a relative path ending in .px")
    return BASE + "/" + quote(table_id, safe="/")


def search_tables(query, limit=10):
    response = requests.get(BASE, params={"query": query}, timeout=60)
    response.raise_for_status()
    rows = response.json()
    if not isinstance(rows, list):
        raise ValueError("Unexpected StatFin search response")
    return [{**row, "table_id": row.get("path", "").strip("/") + "/" + row["id"]}
            for row in rows[:limit]]


def get_metadata(table_id):
    response = requests.get(_url(table_id), timeout=60)
    response.raise_for_status()
    return response.json()


def get_data(table_id, selections, output_format="json-stat2"):
    """Fetch data; selections map variable IDs to PxWeb filter/values objects."""
    query = [{"code": code, "selection": selection} for code, selection in selections.items()]
    response = requests.post(_url(table_id), json={"query": query, "response": {"format": output_format}}, timeout=60)
    response.raise_for_status()
    return response.json() if output_format in ("json-stat2", "json-stat", "json") else response.text


def selection(table_id, dimensions):
    meta = get_metadata(table_id)
    variables = meta["variables"]
    times = [v for v in variables if v.get("time")]
    others = [v for v in variables if not v.get("time")]
    if len(times) != 1 or not isinstance(dimensions, dict) or set(dimensions) != {v["code"] for v in others}:
        raise ValueError("Select one code for every non-time StatFin dimension")
    labels = []
    for v in others:
        code = dimensions[v["code"]]
        if not isinstance(code, str) or code not in v["values"]:
            raise ValueError(f"Unknown code {code!r} for {v['code']}")
        labels.append(v["valueTexts"][v["values"].index(code)])
    return " · ".join([meta.get("title", table_id), *labels]), meta, times[0]["code"]


def get_timeseries(table_id, dimensions):
    _, _, time = selection(table_id, dimensions)
    selections = {key: {"filter": "item", "values": [value]} for key, value in dimensions.items()}
    selections[time] = {"filter": "all", "values": ["*"]}
    data = get_data(table_id, selections)
    ids, sizes = data["id"], data["size"]
    if len(ids) != len(sizes) or set(ids) != set(dimensions) | {time}:
        raise ValueError("Unexpected StatFin response dimensions")
    for key, size in zip(ids, sizes, strict=True):
        index = data["dimension"][key]["category"]["index"]
        if len(index) != size or (key != time and (size != 1 or dimensions[key] not in index)):
            raise ValueError("StatFin response does not match selected series")
    index = data["dimension"][time]["category"]["index"]
    periods = sorted(index, key=index.get) if isinstance(index, dict) else index
    values = data["value"]
    if not isinstance(values, (list, dict)) or (isinstance(values, list) and len(values) != len(periods)):
        raise ValueError("Unexpected StatFin observation count")
    result, seen, frequencies = [], set(), set()
    for i, period in enumerate(periods):
        date = period_date(period)
        frequencies.add("annual" if len(period) == 4 else "quarterly" if re.search(r"[KQ]", period) else "monthly")
        if date in seen:
            raise ValueError("Duplicate StatFin period")
        seen.add(date)
        result.append((date, values.get(str(i)) if isinstance(values, dict) else values[i]))
    if len(frequencies) > 1:
        raise ValueError("StatFin series contains mixed frequencies")
    return result


def identifier(table_id, dimensions):
    return table_id + ":" + json.dumps(dimensions, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
