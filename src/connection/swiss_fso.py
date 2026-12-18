"""Swiss Federal Statistical Office SDMX catalogue and observations."""

import csv
import io
import re

import requests

from config.url_path import SWISS_FSO_API_URL
from .insee_fr import period_date

STRUCTURE_ACCEPT = "application/vnd.sdmx.structure+json;version=1.0"


def _segment(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*", value):
        raise ValueError(f"Invalid Swiss FSO identifier: {value!r}")
    return value


def _get(path, *, params=None, accept=None):
    try:
        response = requests.get(f"{SWISS_FSO_API_URL}/{path}", params=params,
                                headers={"Accept": accept} if accept else {}, timeout=90)
        response.raise_for_status()
        return response
    except requests.RequestException as exc:
        raise RuntimeError(f"Swiss FSO request failed: {path}") from exc


def search_dataflows(query):
    """Search dataflow names and identifiers, retaining agency and version."""
    flows = _get("dataflow/all/all/latest", accept=STRUCTURE_ACCEPT).json()["data"]["dataflows"]
    terms = query.casefold().split()
    return [{"id": f["id"], "agency": f["agencyID"], "version": f["version"],
             "title": f.get("name") or f["id"]} for f in flows
            if all(term in (str(f.get("name", "")) + " " + str(f.get("names", "")) + " " + f["id"]).casefold()
                   for term in terms)]


def get_structure(agency_id, flow_id, version):
    """Return the complete SDMX structure, including referenced codelists."""
    ref = "/".join(_segment(x) for x in (agency_id, flow_id, version))
    return _get(f"dataflow/{ref}", params={"references": "all"}, accept=STRUCTURE_ACCEPT).json()


def get_dimensions(agency_id, flow_id, version):
    """Return ordered non-time dimensions and the full structural metadata."""
    structure = get_structure(agency_id, flow_id, version)
    dsds = structure.get("data", {}).get("dataStructures", [])
    if len(dsds) != 1:
        raise ValueError("Swiss FSO response must contain one data structure")
    dimlist = dsds[0].get("dataStructureComponents", {}).get("dimensionList", {})
    dimensions = [d for d in dimlist.get("dimensions", []) if d.get("id") != "TIME_PERIOD" and d.get("type") != "TimeDimension"]
    if not dimensions or any("id" not in d or "position" not in d for d in dimensions):
        raise ValueError("Swiss FSO structure has no ordered dimensions")
    dimensions.sort(key=lambda d: int(d["position"]))
    return {"dimensions": dimensions, "structure": structure}


def get_data(agency_id, flow_id, version, key, *, start_period=None):
    """Return raw CSV rows; empty key components are SDMX wildcards."""
    ref = ",".join(_segment(x) for x in (agency_id, flow_id, version))
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_@\-$]*(?:\.[A-Za-z0-9_@\-$]*)*", key):
        raise ValueError("Invalid Swiss FSO series key")
    params = {"dimensionAtObservation": "AllDimensions", "format": "csvfile"}
    if start_period is not None:
        params["startPeriod"] = start_period
    response = _get(f"data/{ref}/{key}", params=params)
    reader = csv.DictReader(io.StringIO(response.text.lstrip("\ufeff")))
    if not reader.fieldnames or not {"TIME_PERIOD", "OBS_VALUE"} <= set(reader.fieldnames):
        raise ValueError("Unexpected Swiss FSO CSV response")
    return list(reader)


def series_parameters(flow_ref, members):
    parts = flow_ref.split(",")
    if len(parts) != 3:
        raise ValueError("Swiss FSO flow reference must be agency,id,version")
    agency_id, flow_id, version = map(_segment, parts)
    if version.lower() == "latest":
        raise ValueError("Use an exact Swiss FSO dataflow version")
    info = get_dimensions(agency_id, flow_id, version)
    dims = info["dimensions"]
    if set(members) != {d["id"] for d in dims}:
        raise ValueError("Provide one code for every Swiss FSO non-time dimension")
    codes = [members[d["id"]] for d in dims]
    if any(not isinstance(c, str) or not re.fullmatch(r"[A-Za-z0-9_@\-$]+", c) for c in codes):
        raise ValueError("Provide one nonempty code per Swiss FSO dimension")
    flows = info["structure"].get("data", {}).get("dataflows", [])
    title = flows[0].get("name", flow_id) if len(flows) == 1 else flow_id
    return " · ".join([title, *codes]), {"agency_id": agency_id, "flow_id": flow_id, "version": version, "key": ".".join(codes)}


def single_series(agency_id, flow_id, version, key):
    info = get_dimensions(agency_id, flow_id, version)
    dims = info["dimensions"]
    codes = key.split(".")
    if len(codes) != len(dims) or any(not re.fullmatch(r"[A-Za-z0-9_@\-$]+", c) for c in codes):
        raise ValueError("Swiss FSO download requires one code for every non-time dimension")
    selected = dict(zip((d["id"] for d in dims), codes, strict=True))
    rows = get_data(agency_id, flow_id, version, key)
    if not rows:
        raise ValueError("No observations for Swiss FSO series")
    periods = set()
    for row in rows:
        if any(row.get(k) != v for k, v in selected.items()):
            raise ValueError("Swiss FSO response does not match the selected dimensions")
        period = period_date(row["TIME_PERIOD"])
        if period in periods:
            raise ValueError("Swiss FSO response contains duplicate periods")
        periods.add(period)
    return info, selected, rows
