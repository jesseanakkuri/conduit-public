"""CBS StatLine OData v3 catalogue and single-series selections."""

import json
import re
from datetime import date
from urllib.parse import urljoin, urlparse

import requests

from config.url_path import CBS_API_URL as BASE

CATALOG = BASE + "/ODataCatalog/Tables"
TABLES = BASE + "/ODataFeed/OData"


def _key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_]+", value):
        raise ValueError(f"Invalid CBS identifier: {value!r}")
    return value


def _pages(url, params=None):
    params = {"$format": "json", **(params or {})}
    seen = set()
    while url:
        if url in seen or urlparse(url).hostname != "opendata.cbs.nl" or urlparse(url).scheme != "https":
            raise ValueError("Invalid or repeated CBS pagination link")
        seen.add(url)
        response = requests.get(url, params=params, timeout=60)
        response.raise_for_status()
        payload = response.json()
        rows = payload.get("value")
        if not isinstance(rows, list):
            raise ValueError("Unexpected CBS response")
        yield from rows
        next_url = payload.get("odata.nextLink") or payload.get("@odata.nextLink")
        url = urljoin(url, next_url) if next_url else None
        params = None


def search_tables(query, limit=10):
    """Search English table titles. Results describe tables, not series."""
    escaped = query.replace("'", "''")
    return list(_pages(CATALOG, {"$select": "Identifier,Title,Language,Period,Updated,RecordCount",
                                  "$filter": f"Language eq 'en' and substringof('{escaped}', Title)",
                                  "$top": limit}))


def get_properties(table_id):
    return list(_pages(f"{TABLES}/{_key(table_id)}/DataProperties"))


def get_table_info(table_id):
    rows = list(_pages(f"{TABLES}/{_key(table_id)}/TableInfos"))
    if len(rows) != 1:
        raise ValueError("CBS table information missing or ambiguous")
    return rows[0]


def get_dimension(table_id, dimension):
    return list(_pages(f"{TABLES}/{_key(table_id)}/{_key(dimension)}"))


def selection(table_id, measure, dimensions, frequency=None):
    if frequency not in (None, "annual", "quarterly", "monthly"):
        raise ValueError("CBS frequency must be annual, quarterly or monthly")
    _key(table_id); _key(measure)
    if not isinstance(dimensions, dict) or any(not isinstance(v, str) for v in dimensions.values()):
        raise ValueError("CBS dimensions must map dimension keys to codes")
    for key in dimensions:
        _key(key)
    props = get_properties(table_id)
    topics = {p.get("Key"): p for p in props if p.get("Type") == "Topic"}
    dims = {p.get("Key"): p for p in props if p.get("Type") in ("Dimension", "GeoDimension")}
    times = [p.get("Key") for p in props if p.get("Type") == "TimeDimension"]
    if measure not in topics or len(times) != 1 or set(dimensions) != set(dims):
        raise ValueError("Select one CBS topic and a code for every non-time dimension")
    selected = {}
    for key, code in sorted(dimensions.items()):
        values = get_dimension(table_id, key)
        match = next((v for v in values if v.get("Key") == code), None)
        if match is None:
            raise ValueError(f"Unknown CBS code {code!r} for {key}")
        selected[key] = match
    info = get_table_info(table_id)
    title = " · ".join([info.get("Title", table_id), topics[measure].get("Title", measure),
                        *(v.get("Title", dimensions[k]) for k, v in selected.items())])
    params = {"table_id": table_id, "measure": measure, "dimensions": dimensions}
    if frequency is not None:
        params["frequency"] = frequency
        title += " · " + frequency
    return title, params, {
        "table": info, "measure": topics[measure], "dimensions": selected, "time_dimension": times[0]}


def period_date(value):
    match = re.fullmatch(r"(\d{4})(JJ00|MM(0[1-9]|1[0-2])|KW0([1-4]))", str(value).strip())
    if not match:
        raise ValueError(f"Unsupported CBS period: {value!r}")
    month = int(match[3]) if match[3] else 3 * (int(match[4]) - 1) + 1 if match[4] else 1
    return date(int(match[1]), month, 1).isoformat()


def get_timeseries(table_id, measure, dimensions, frequency=None):
    _, _, evidence = selection(table_id, measure, dimensions, frequency)
    time = evidence["time_dimension"]
    filters = " and ".join(f"{k} eq '{v.replace(chr(39), chr(39)*2)}'" for k, v in sorted(dimensions.items()))
    params = {"$select": ",".join([time, measure, *sorted(dimensions)])}
    if filters:
        params["$filter"] = filters
    rows = _pages(f"{TABLES}/{table_id}/TypedDataSet", params)
    result, seen, frequencies = [], set(), set()
    for row in rows:
        if any(row.get(k) != v for k, v in dimensions.items()):
            raise ValueError("CBS returned observations outside the selected dimensions")
        raw_period = row.get(time)
        period = period_date(raw_period)
        code = str(raw_period).strip()[4:6]
        row_frequency = {"JJ": "annual", "KW": "quarterly", "MM": "monthly"}[code]
        if frequency and row_frequency != frequency:
            continue
        frequencies.add(row_frequency)
        if len(frequencies) > 1:
            raise ValueError("CBS selection contains multiple frequencies; specify frequency")
        if period in seen:
            raise ValueError(f"Duplicate CBS period: {period}")
        seen.add(period)
        result.append((period, row[measure]))
    if not result:
        raise ValueError("No observations for CBS selection")
    return result


def identifier(table_id, measure, dimensions, frequency=None):
    result = table_id + ":" + measure + ":" + json.dumps(dimensions, sort_keys=True, separators=(",", ":"))
    return result + (":" + frequency if frequency else "")
