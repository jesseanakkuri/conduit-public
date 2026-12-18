"""ABS SDMX dataflow discovery, dimensions, and single-series retrieval."""

import csv
import io
import re
from urllib.parse import quote
from xml.etree import ElementTree as ET

import requests

from config.url_path import ABS_API_URL

STRUCTURE = "{http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure}"
COMMON = "{http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common}"


def _get(path, **kwargs):
    response = requests.get(f"{ABS_API_URL}/{path}", timeout=60, **kwargs)
    response.raise_for_status()
    return response


def search_dataflows(query):
    root = ET.fromstring(_get("dataflow").content)
    terms = query.casefold().split()
    return [{"id": flow.get("id"), "version": flow.get("version"),
             "title": flow.findtext(COMMON + "Name", default=""),
             "agency": flow.get("agencyID")}
            for flow in root.iter(STRUCTURE + "Dataflow")
            if all(term in (flow.findtext(COMMON + "Name", default="") + " " +
                            flow.get("id", "")).casefold() for term in terms)]


def get_dimensions(flow_id, version="latest"):
    root = ET.fromstring(_get(
        f"dataflow/ABS/{quote(flow_id, safe='')}/{quote(version, safe='')}",
        params={"references": "descendants"},
    ).content)
    flows = list(root.iter(STRUCTURE + "Dataflow"))
    if len(flows) != 1:
        raise ValueError("ABS response did not identify one dataflow")
    ref = flows[0].find(".//" + STRUCTURE + "Structure/Ref")
    structures = list(root.iter(STRUCTURE + "DataStructure"))
    if ref is not None:
        structures = [s for s in structures if s.get("id") == ref.get("id")
                      and s.get("version") == ref.get("version")]
    if len(structures) != 1:
        raise ValueError("ABS response did not identify one data structure")
    lists = {(c.get("id"), c.get("version")): c for c in root.iter(STRUCTURE + "Codelist")}
    dimensions = []
    dimension_list = structures[0].find(".//" + STRUCTURE + "DimensionList")
    for dim in dimension_list.findall(STRUCTURE + "Dimension"):
        enumeration = dim.find(".//" + STRUCTURE + "Enumeration/Ref")
        codes = {}
        if enumeration is not None:
            codelist = lists.get((enumeration.get("id"), enumeration.get("version")))
            if codelist is not None:
                codes = {c.get("id"): c.findtext(COMMON + "Name", default=c.get("id"))
                         for c in codelist.findall(STRUCTURE + "Code")}
        dimensions.append({"id": dim.get("id"), "position": int(dim.get("position")),
                           "codes": codes})
    dimensions.sort(key=lambda dim: dim["position"])
    return {"id": flow_id, "version": flows[0].get("version"),
            "title": flows[0].findtext(COMMON + "Name", default=""), "dimensions": dimensions}


def series_parameters(flow_id, members, version="latest"):
    structure = get_dimensions(flow_id, version)
    dimensions = structure["dimensions"]
    if set(members) != {d["id"] for d in dimensions}:
        raise ValueError("Provide exactly one code for every dimension returned by get_dimensions")
    for dim in dimensions:
        code = members[dim["id"]]
        if not isinstance(code, str) or not code or any(c in code for c in ".+/"):
            raise ValueError(f"Provide one code for {dim['id']}")
        if dim["codes"] and code not in dim["codes"]:
            raise ValueError(f"Unknown code {code!r} for {dim['id']}")
    key = ".".join(members[d["id"]] for d in dimensions)
    title = " · ".join([structure["title"]] + [
        d["codes"].get(members[d["id"]], members[d["id"]]) for d in dimensions
    ])
    return title, {"flow_id": flow_id, "version": structure["version"], "key": key}


def get_data(flow_id, version, key, *, latest=None):
    if not re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*", key):
        raise ValueError("ABS download requires exactly one code for each dimension")
    response = _get(f"data/ABS,{quote(flow_id, safe='')},{quote(version, safe='')}/{key}",
                    headers={"Accept": "application/vnd.sdmx.data+csv;file=true"},
                    params={"lastNObservations": latest} if latest else None)
    rows = list(csv.DictReader(io.StringIO(response.text)))
    if rows and not {"TIME_PERIOD", "OBS_VALUE"} <= rows[0].keys():
        raise ValueError("Unexpected ABS CSV format")
    return rows


def metadata(flow_id, version, key):
    structure = get_dimensions(flow_id, version)
    codes = key.split(".")
    if len(codes) != len(structure["dimensions"]):
        raise ValueError("Series key does not match ABS dimension count")
    dimensions = {dim["id"]: {"code": code, "label": dim["codes"].get(code)}
                  for dim, code in zip(structure["dimensions"], codes, strict=True)}
    rows = get_data(flow_id, version, key, latest=1)
    attributes = {k: v for k, v in rows[0].items()
                  if k not in dimensions and k not in ("TIME_PERIOD", "OBS_VALUE")} if rows else {}
    return structure, dimensions, attributes


def period_date(period):
    semester = re.fullmatch(r"(\d{4})-S([12])", period)
    if semester:
        return f"{semester[1]}-{'01' if semester[2] == '1' else '07'}-01"
    match = re.fullmatch(r"(\d{4})-Q([1-4])", period)
    if match:
        return f"{match[1]}-{(int(match[2]) - 1) * 3 + 1:02}-01"
    return period
