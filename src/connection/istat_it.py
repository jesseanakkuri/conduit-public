"""Istat SDMX dataflows, dimensions and single-series observations."""

import csv
import io
import re
from urllib.parse import quote
from xml.etree import ElementTree as ET

import requests

from config.url_path import ISTAT_API_URL
from .insee_fr import period_date

STRUCTURE = "{http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure}"
COMMON = "{http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common}"
LANG = "{http://www.w3.org/XML/1998/namespace}lang"
XML_ACCEPT = "application/vnd.sdmx.structure+xml;version=2.1"
CSV_ACCEPT = "application/vnd.sdmx.data+csv;version=1.0.0"


def _get(path, accept=XML_ACCEPT):
    try:
        response = requests.get(f"{ISTAT_API_URL}/{path}", headers={"Accept": accept,
                                "Accept-Language": "en"}, timeout=90)
        response.raise_for_status()
        return response
    except requests.RequestException as exc:
        raise RuntimeError(f"Istat request failed: {path}") from exc


def _name(element):
    names = element.findall(COMMON + "Name")
    return next((n.text for n in names if n.get(LANG) == "en" and n.text), None) or next(
        (n.text for n in names if n.text), element.get("id", ""))


def _segment(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*", value):
        raise ValueError(f"Invalid Istat identifier: {value!r}")
    return quote(value, safe="")


def search_dataflows(query):
    """Search the Istat dataflow catalogue by name or code."""
    root = ET.fromstring(_get("dataflow").content)
    terms = query.casefold().split()
    results = []
    for flow in root.iter(STRUCTURE + "Dataflow"):
        names = " ".join(n.text or "" for n in flow.findall(COMMON + "Name"))
        if all(word in (names + " " + flow.get("id", "")).casefold() for word in terms):
            results.append({"id": flow.get("id"), "agency": flow.get("agencyID"),
                            "version": flow.get("version"), "title": _name(flow)})
    return results


def get_dimensions(flow_id, version="latest", agency="IT1"):
    """Get ordered dimensions and their codelist references for a dataflow."""
    path = f"dataflow/{_segment(agency)}/{_segment(flow_id)}/{_segment(version)}"
    root = ET.fromstring(_get(path).content)
    flows = list(root.iter(STRUCTURE + "Dataflow"))
    if len(flows) != 1:
        raise ValueError("Istat response did not identify one dataflow")
    flow = flows[0]
    ref = flow.find(STRUCTURE + "Structure/Ref")
    if ref is None:
        raise ValueError("Istat dataflow has no structure reference")
    path = "datastructure/" + "/".join(_segment(ref.get(k)) for k in ("agencyID", "id", "version"))
    structure = ET.fromstring(_get(path).content)
    dimension_list = structure.find(".//" + STRUCTURE + "DimensionList")
    if dimension_list is None:
        raise ValueError("Istat data structure has no dimensions")
    dimensions = []
    for dim in dimension_list.findall(STRUCTURE + "Dimension"):
        enum = dim.find(".//" + STRUCTURE + "Enumeration/Ref")
        codelist = {k: enum.get(k) for k in ("agencyID", "id", "version")} if enum is not None else None
        dimensions.append({"id": dim.get("id"), "position": int(dim.get("position")), "codelist": codelist})
    dimensions.sort(key=lambda d: d["position"])
    if not dimensions:
        raise ValueError("Istat data structure has no series dimensions")
    return {"id": flow_id, "agency": flow.get("agencyID"), "version": flow.get("version"),
            "title": _name(flow), "dimensions": dimensions}


def get_codes(dimension):
    """Return code labels for one dimension from its referenced codelist."""
    ref = dimension.get("codelist")
    if not ref:
        return {}
    path = "codelist/" + "/".join(_segment(ref[k]) for k in ("agencyID", "id", "version"))
    root = ET.fromstring(_get(path).content)
    return {code.get("id"): _name(code) for code in root.iter(STRUCTURE + "Code")}


def series_parameters(flow_id, members, version="latest", agency="IT1"):
    structure = get_dimensions(flow_id, version, agency)
    dims = structure["dimensions"]
    if set(members) != {d["id"] for d in dims}:
        raise ValueError("Provide one code for every Istat series dimension")
    codes = [members[d["id"]] for d in dims]
    if any(not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_@\-$]+", code) for code in codes):
        raise ValueError("Provide one nonempty code per Istat dimension")
    key = ".".join(codes)
    return " · ".join([structure["title"], *codes]), {
        "flow_id": flow_id, "agency_id": structure["agency"], "version": structure["version"], "key": key}


def get_data(flow_id, agency_id, version, key):
    if not re.fullmatch(r"[A-Za-z0-9_@\-$]+(?:\.[A-Za-z0-9_@\-$]+)*", key):
        raise ValueError("Istat download requires a complete single-series key")
    structure = get_dimensions(flow_id, version, agency_id)
    codes = key.split(".")
    if len(codes) != len(structure["dimensions"]):
        raise ValueError("Istat key does not match the dimension count")
    dimensions = {dim["id"]: code for dim, code in zip(structure["dimensions"], codes, strict=True)}
    ref = ",".join(_segment(x) for x in (agency_id, flow_id, version))
    response = _get(f"data/{ref}/{key}", CSV_ACCEPT)
    reader = csv.DictReader(io.StringIO(response.text))
    if not reader.fieldnames or not {"TIME_PERIOD", "OBS_VALUE"} <= set(reader.fieldnames):
        raise ValueError("Unexpected Istat CSV response")
    rows = list(reader)
    if not rows:
        raise ValueError("No observations for Istat series")
    periods = set()
    for row in rows:
        if any(row.get(k) != v for k, v in dimensions.items()):
            raise ValueError("Istat response does not match the selected dimensions")
        period = period_date(row["TIME_PERIOD"])
        if period in periods:
            raise ValueError("Istat response contains duplicate periods or multiple series")
        periods.add(period)
    return rows


def metadata(flow_id, agency_id, version, key):
    structure = get_dimensions(flow_id, version, agency_id)
    codes = key.split(".")
    if len(codes) != len(structure["dimensions"]):
        raise ValueError("Istat key does not match the dimension count")
    dimensions = {dim["id"]: code for dim, code in zip(structure["dimensions"], codes, strict=True)}
    rows = get_data(flow_id, agency_id, version, key)
    if any(any(row.get(k) != v for k, v in dimensions.items()) for row in rows):
        raise ValueError("Istat response does not match the selected dimensions")
    return structure, dimensions, rows[-1]
