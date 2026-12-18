"""INSEE Melodi dataset catalogue and idBank time series."""

import re
import json
from datetime import date
from urllib.parse import quote
import xml.etree.ElementTree as ET

import requests

from config.url_path import INSEE_API_URL

INSEE_BDM_API_URL = "https://api.insee.fr/series/BDM/V1/data/SERIES_BDM"
SDMX_MESSAGE = "http://www.sdmx.org/resources/sdmxml/schemas/v2_1/message"
SDMX_COMMON = "http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common"


def _request(path, **params):
    try:
        response = requests.get(f"{INSEE_API_URL}/{path}", params=params or None, timeout=60)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"INSEE Melodi request failed: {path}") from exc


def label(value):
    if isinstance(value, dict):
        return value.get("en") or value.get("fr")
    if isinstance(value, list):
        return next((v.get("content") for v in value if v.get("lang") == "en"), None) or next(
            (v.get("content") for v in value if v.get("content")), None)
    return value if isinstance(value, str) else None


def search_datasets(query):
    """Search dataset titles and identifiers; results are datasets, not series."""
    rows = _request("catalog/all")
    if not isinstance(rows, list):
        raise ValueError("Unexpected INSEE catalogue response")
    words = query.casefold().split()
    return [row for row in rows if all(word in (str(row.get("identifier", "")) + " " +
            " ".join(v.get("content", "") for v in row.get("title", []) if isinstance(v, dict))).casefold()
            for word in words)]


def get_metadata(series_id):
    if not re.fullmatch(r"[0-9]+", str(series_id)):
        raise ValueError("INSEE idBank must contain digits only; preserve leading zeros")
    rows = _request("data/series/" + quote(str(series_id), safe=""))
    if not isinstance(rows, list) or len(rows) != 1 or str(rows[0].get("idBank")) != str(series_id):
        raise ValueError(f"INSEE series not found or ambiguous: {series_id}")
    return rows[0]


def period_date(period):
    if not isinstance(period, str):
        raise ValueError(f"Unsupported INSEE period: {period!r}")
    quarter = re.fullmatch(r"(\d{4})-?Q([1-4])", period, re.I)
    if quarter:
        return date(int(quarter[1]), 3 * (int(quarter[2]) - 1) + 1, 1).isoformat()
    if re.fullmatch(r"\d{4}", period):
        period += "-01-01"
    elif re.fullmatch(r"\d{4}-\d{2}", period):
        period += "-01"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", period):
        raise ValueError(f"Unsupported INSEE period: {period!r}")
    try:
        return date.fromisoformat(period).isoformat()
    except ValueError as exc:
        raise ValueError(f"Unsupported INSEE period: {period!r}") from exc


def get_timeseries(series_id):
    row = get_metadata(series_id)
    observations = row.get("observations")
    if not isinstance(observations, list):
        raise ValueError(f"Unexpected INSEE observations for {series_id}")
    return _parse_observations(observations, series_id)


def get_bdm_series(series_id):
    """Fetch one INSEE BDM SDMX series and return its metadata and observations."""
    if not re.fullmatch(r"\d+", str(series_id)):
        raise ValueError("INSEE BDM series ID must contain digits only")
    try:
        response = requests.get(f"{INSEE_BDM_API_URL}/{quote(str(series_id), safe='')}", timeout=60)
        response.raise_for_status()
        root = ET.fromstring(response.content)
    except (requests.RequestException, ET.ParseError) as exc:
        raise RuntimeError(f"INSEE BDM request failed: {series_id}") from exc
    rows = root.findall(f".//{{{SDMX_MESSAGE}}}DataSet/Series")
    if len(rows) != 1 or rows[0].get("IDBANK") != str(series_id):
        raise ValueError(f"INSEE BDM series not found or ambiguous: {series_id}")
    row = rows[0]
    observations = []
    for obs in row.findall("Obs"):
        period = obs.get("TIME_PERIOD")
        if period is None:
            raise ValueError(f"INSEE BDM observation has no period: {series_id}")
        observations.append({"period": period, "value": obs.get("OBS_VALUE"),
                             "status": obs.get("OBS_STATUS"), "quality": obs.get("OBS_QUAL")})
    if not observations:
        raise ValueError(f"INSEE BDM series has no observations: {series_id}")
    return {"series": dict(row.attrib), "observations": observations}


def get_bdm_timeseries(series_id):
    """Fetch and parse one INSEE BDM series using the shared date convention."""
    payload = get_bdm_series(series_id)
    return [(period_date(row["period"]), row["value"]) for row in payload["observations"]]


def _parse_observations(observations, series_id):
    result = []
    selected = None
    periods = set()
    for observation in observations:
        dimensions = observation.get("dimensions") or {}
        signature = {k: v for k, v in dimensions.items() if k != "TIME_PERIOD"}
        if selected is None:
            selected = signature
        elif selected != signature:
            raise ValueError(f"INSEE selection contains multiple series: {series_id}")
        measures = observation.get("measures") or {}
        if len(measures) != 1:
            raise ValueError(f"Expected one measure per INSEE observation for {series_id}")
        measure = next(iter(measures.values()))
        if not isinstance(measure, dict) or "value" not in measure:
            raise ValueError(f"Unexpected INSEE measure for {series_id}")
        period = period_date(dimensions.get("TIME_PERIOD"))
        if period in periods:
            raise ValueError(f"Duplicate INSEE period for {series_id}: {period}")
        periods.add(period)
        result.append((period, measure["value"]))
    return result


def dataset_series(dataset_id, filters):
    """Fetch a dataset selection, rejecting incomplete or ambiguous series."""
    if not re.fullmatch(r"[A-Za-z0-9_]+", dataset_id) or not filters or any(
        not re.fullmatch(r"[A-Za-z0-9_]+", k) or not isinstance(v, str) for k, v in filters.items()
    ):
        raise ValueError("Provide a dataset ID and dimension filters")
    observations = []
    page = 1
    while True:
        payload = _request("data/" + dataset_id, **filters, maxResult=1000, page=page)
        rows = payload.get("observations")
        if not isinstance(rows, list):
            raise ValueError("Unexpected INSEE dataset response")
        observations.extend(rows)
        if not (payload.get("paging") or {}).get("next"):
            break
        if not rows:
            raise ValueError("Empty INSEE page with a next link")
        page += 1
    if not observations:
        raise ValueError("No observations for INSEE dataset selection")
    parsed = _parse_observations(observations, dataset_id)
    return observations, parsed


def dataset_identifier(dataset_id, filters):
    return dataset_id + ":" + json.dumps(filters, sort_keys=True, separators=(",", ":"))
