"""Statbel be.STAT view discovery and single-series extraction."""

import json
import re
from datetime import date
from uuid import UUID

import requests

from config.url_path import STATBEL_API_URL as BASE



def _id(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise ValueError(f"Invalid be.STAT view ID: {value!r}") from None


def _get(path):
    response = requests.get(BASE + path, timeout=60)
    response.raise_for_status()
    return response.json()


def list_views():
    """Return the provider's standard view catalogue without assuming its schema."""
    return _get("/views/")


def list_datasources():
    return _get("/datasources/")


def get_view(view_id):
    return _get("/views/" + _id(view_id))


def get_datasource(datasource_id):
    return _get("/datasources/" + _id(datasource_id))


def get_facts(view_id):
    payload = _get("/views/" + _id(view_id) + "/result/JSON")
    if not isinstance(payload, dict) or not isinstance(payload.get("facts"), list) or any(not isinstance(row, dict) for row in payload["facts"]):
        raise ValueError("Unexpected be.STAT facts response")
    return payload["facts"]


def period_date(value):
    value = str(value).strip()
    quarter = re.fullmatch(r"([1-4])(?:st|nd|rd|th) quarter (\d{4})", value)
    if quarter:
        return date(int(quarter[2]), 3 * (int(quarter[1]) - 1) + 1, 1).isoformat(), "quarterly"
    months = "january february march april may june july august september october november december".split()
    match = re.fullmatch(r"([a-z]+) (\d{4})(?: \(prel\.\))?", value.casefold())
    if match and match[1] in months:
        return date(int(match[2]), months.index(match[1]) + 1, 1).isoformat(), "monthly"
    if re.fullmatch(r"\d{4}", value):
        return date(int(value), 1, 1).isoformat(), "annual"
    match = re.fullmatch(r"(\d{4})[- ]?[Qq]([1-4])", value)
    if match:
        return date(int(match[1]), 3 * (int(match[2]) - 1) + 1, 1).isoformat(), "quarterly"
    match = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", value)
    if match:
        return date(int(match[1]), int(match[2]), int(match[3] or 1)).isoformat(), "daily" if match[3] else "monthly"
    # The documented petroleum example uses Dutch abbreviated dates, e.g. 14dec26.
    match = re.fullmatch(r"(\d{1,2})(jan|feb|mrt|apr|mei|jun|jul|aug|sep|okt|nov|dec)(\d{2}|\d{4})", value.casefold())
    if match:
        month = ("jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec").index(match[2]) + 1
        year = int(match[3])
        if len(match[3]) == 2:
            year += 2000 if year <= 68 else 1900
        return date(year, month, int(match[1])).isoformat(), "daily"
    raise ValueError(f"Unsupported be.STAT period: {value!r}")


def selection(view_id, time_column, value_column, dimensions):
    view_id = _id(view_id)
    if not isinstance(time_column, str) or not time_column or not isinstance(value_column, str) or not value_column or time_column == value_column:
        raise ValueError("Select distinct time and value columns")
    if not isinstance(dimensions, dict) or any(not isinstance(k, str) or (v is not None and (not isinstance(v, (str, int, float)) or isinstance(v, bool))) for k, v in dimensions.items()) or set(dimensions) & {time_column, value_column}:
        raise ValueError("Dimensions must map column names to scalar values")
    facts = get_facts(view_id)
    required = {time_column, value_column, *dimensions}
    if not facts or any(not required <= row.keys() for row in facts):
        raise ValueError("be.STAT facts do not contain all selected columns")
    rows = [row for row in facts if all(row[k] == v for k, v in dimensions.items())]
    if not rows:
        raise ValueError("No observations for be.STAT selection")
    # Text columns are dimensions. Refuse an implicit multi-member selection.
    other = set().union(*(row.keys() for row in rows)) - required
    for key in other:
        if key == "Year" and time_column in ("Month", "Quarter") and all(
            period_date(row[time_column])[0][:4] == str(row[key]) for row in rows
        ):
            continue
        values = [row.get(key) for row in rows]
        if any(isinstance(v, str) for v in values) and len({json.dumps(v, sort_keys=True) for v in values}) > 1:
            raise ValueError(f"Select a single be.STAT member for {key}")
    result, seen, frequencies = [], set(), set()
    for row in rows:
        period, frequency = period_date(row[time_column])
        if period in seen:
            raise ValueError(f"Duplicate be.STAT period: {period}")
        seen.add(period)
        frequencies.add(frequency)
        result.append((period, row[value_column]))
    if len(frequencies) != 1:
        raise ValueError("be.STAT selection contains multiple frequencies")
    params = dict(view_id=view_id, time_column=time_column, value_column=value_column, dimensions=dimensions)
    title = " · ".join([view_id, value_column, *(str(v) for _, v in sorted(dimensions.items()))])
    evidence = {"view": get_view(view_id), "time_column": time_column, "value_column": value_column, "dimensions": dimensions}
    return title, params, evidence, result, next(iter(frequencies))


def get_timeseries(**parameters):
    return selection(**parameters)[3]


def identifier(view_id, time_column, value_column, dimensions):
    return json.dumps([_id(view_id), time_column, value_column, dimensions], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
