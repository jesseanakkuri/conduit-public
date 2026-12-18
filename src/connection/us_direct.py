"""Curated US publisher keys. Share release downloads within a single refresh."""

import csv
import io
import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime, timedelta
from math import isfinite
from pathlib import Path
from zipfile import ZipFile

import requests

ROUTES = json.loads(
    (Path(__file__).resolve().parents[2] / "config/us_direct.json").read_text()
)
BY_KEY = {(s["agency"], s["key"]): s for s in ROUTES.values() if s["agency"] != "bis"}
NAMES = {
    "bea": "Bureau of Economic Analysis",
    "bls": "Bureau of Labor Statistics",
    "fed": "Federal Reserve",
}
FED = "https://www.federalreserve.gov/"
URLS = {
    "Fed H15": FED + "releases/h15/data/FRB_H15_xml.zip",
    "Fed IORB": FED + "releases/prates/data/FRB_PRATES_xml.zip",
    "Fed target": FED + "monetarypolicy/openmarket.htm",
    "Fed G17": FED + "releases/g17/ipdisk/ip_sa.txt",
    "Fed Z1": FED + "releases/z1/current/z1_csv_files.zip",
    "BLS": "https://api.bls.gov/publicAPI/v2/timeseries/data/",
    **{
        "BEA " + f: "https://apps.bea.gov/national/Release/TXT/NipaData" + f + ".txt"
        for f in "QM"
    },
}


def feed(spec):
    if spec["feed"] == "BEA":
        return "BEA M" if spec["fields"]["frequency"] == "monthly" else "BEA Q"
    return spec["feed"]


def title(spec):
    fields = spec["fields"]
    basis = fields["price_basis"]
    prefix = basis + " " if basis in ("real", "nominal") else ""
    return f"{prefix}{fields['concept']} ({spec['key']})"


def matches(agency, query):
    for old, spec in ROUTES.items():
        provider, key, legacy = spec["agency"], spec["key"], old.split(":")[-1]
        if (
            provider == agency
            and "fields" in spec
            and (
                query.casefold() in title(spec).casefold()
                or query.casefold() == legacy.casefold()
            )
        ):
            yield title(spec), {"key": key}


def metadata(agency, key):
    spec = BY_KEY[agency, key]
    return dict(
        **spec["fields"],
        series_id=key,
        name_from_provider=title(spec),
        evidence={
            "publisher": NAMES[agency],
            "source_url": URLS[feed(spec)],
            "native_key": key,
            "release": feed(spec),
            "title_type": "curated",
        },
    )


def period(year, kind, n):
    if kind not in ("M", "Q") or not 1 <= n <= (4 if kind == "Q" else 12):
        raise ValueError("Invalid reporting period")
    return date(int(year), (n - 1) * 3 + 1 if kind == "Q" else n, 1)


def put(series, day, value):
    if day in series or not isfinite(value):
        raise ValueError("Duplicate date or invalid observation")
    series[day] = value


def nipa(raw, keys, kind):
    rows = csv.reader(io.StringIO(raw.decode("utf-8-sig")))
    if next(rows, []) != ["%SeriesCode", "Period", "Value"]:
        raise ValueError("Unknown NIPA layout")
    out = {k: {} for k in keys}
    if "W326RC+B456RC" in keys:
        out.update(W326RC={}, B456RC={})
    for row in rows:
        if not row or row[0] not in out:
            continue
        key, stamp, value = row
        if value.strip() in ("", "---", "...", "NA"):
            continue
        if stamp[4] != kind:
            raise ValueError("Unexpected NIPA frequency")
        factor = 1 if key in ("A191RD", "DPCERG") else 1000
        put(
            out[key],
            period(stamp[:4], kind, int(stamp[5:])),
            float(value.replace(",", "")) / factor,
        )
    if "W326RC+B456RC" in keys:
        net, depr = out.pop("W326RC"), out.pop("B456RC")
        for day in net.keys() & depr.keys():
            put(out["W326RC+B456RC"], day, net[day] + depr[day])
    return out


def parse_bls(data, keys, first, end):
    if data.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError(f"BLS rejected {first}–{end}. Check API limits.")
    out = {}
    for series in data["Results"]["series"]:
        key = series["seriesID"]
        if key not in keys or key in out:
            raise ValueError("Unexpected BLS series")
        out[key] = {}
        for row in series["data"]:
            code = row["period"]
            if code in ("M13", "Q05") or row["value"] == "-":
                continue
            if not first <= int(row["year"]) <= end or code[0] != (
                "Q" if key == "PRS85006113" else "M"
            ):
                raise ValueError("Unexpected BLS period")
            put(
                out[key],
                period(row["year"], code[0], int(code[1:])),
                float(row["value"]),
            )
    if set(out) != set(keys):
        raise ValueError("BLS omitted requested series")
    return out


def bls(keys, year, resume=None):
    """A resume directory belongs to one explicit batch vintage."""
    out = {key: {} for key in keys}
    for first in range(1913, year + 1, 10):
        end = min(year, first + 9)
        path = resume / f"{first}-{end}.json" if resume else None
        if path and path.exists():
            data = json.loads(path.read_text())
        else:
            body = {
                "seriesid": sorted(keys),
                "startyear": str(first),
                "endyear": str(end),
            }
            if os.getenv("BLS_API_KEY"):
                body["registrationkey"] = os.environ["BLS_API_KEY"]
            response = requests.post(URLS["BLS"], json=body, timeout=60)
            response.raise_for_status()
            data = response.json()
        batch = parse_bls(data, keys, first, end)
        if path and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            temp.write_text(
                json.dumps({"status": "REQUEST_SUCCEEDED", "Results": data["Results"]})
            )
            temp.replace(path)
        for key, points in batch.items():
            out[key].update(points)
    return out


def fed_xml(raw, keys, name):
    out = {k: {} for k in keys}
    with ZipFile(io.BytesIO(raw)) as archive, archive.open(name) as stream:
        for _, element in ET.iterparse(stream):
            if element.tag.endswith("}Series"):
                key = element.get("SERIES_NAME")
                if key in out:
                    for obs in element:
                        if obs.get("OBS_STATUS") == "A":
                            put(
                                out[key],
                                date.fromisoformat(obs.attrib["TIME_PERIOD"]),
                                float(obs.attrib["OBS_VALUE"]),
                            )
                element.clear()
    return out


def production(raw, keys):
    out = {k: {} for k in keys}
    for line in raw.decode("ascii").splitlines():
        parts = line.replace('"', "").split()
        if not parts or parts[0] not in out:
            continue
        if not 3 <= len(parts) <= 14:
            raise ValueError("Unexpected G17 width")
        for month, v in enumerate(parts[2:], 1):
            if v not in ("ND", "NA", "..."):
                put(out[parts[0]], date(int(parts[1]), month, 1), float(v))
    return out


def savings(raw):
    key = "FA156007016.Q"
    out = {key: {}}
    with ZipFile(io.BytesIO(raw)) as archive, archive.open("csv/S1P_t.csv") as file:
        for row in csv.DictReader(io.TextIOWrapper(file, encoding="utf-8-sig")):
            if row[key] not in ("ND", "NA", ""):
                year, n = row["date"].split(":Q")
                put(out[key], period(year, "Q", int(n)), float(row[key]))
    return out


def targets(raw, today):
    events = {}
    for y, block in re.findall(
        r"<h4>(20\d\d)</h4>(.*?)</table>", raw.decode(), re.DOTALL
    ):
        for tr in re.findall("<tr>(.*?)</tr>", block, re.DOTALL):
            cells = re.findall(r"<td[^>]*>([^<]+)", tr)
            if len(cells) != 4 or int(y) < 2008:
                continue
            day = datetime.strptime(y + " " + cells[0].strip(), "%Y %B %d").date()
            if day < date(2008, 12, 16):
                continue
            low, high = map(float, cells[-1].split("-"))
            if low > high or day in events:
                raise ValueError("Invalid target range")
            events[day] = (low, high)
    out = {"target_lower": {}, "target_upper": {}}
    day = date(2008, 12, 16)
    if day not in events or max(events).year < today.year - 2:
        raise ValueError("Incomplete policy rate table")
    while day <= today:
        if day in events:
            lo, hi = events[day]
        put(out["target_lower"], day, lo)
        put(out["target_upper"], day, hi)
        day += timedelta(days=1)
    return out


def release(name, *, resume=None):
    keys = {k for (_, k), s in BY_KEY.items() if feed(s) == name}
    today = datetime.now(UTC).date()
    if name == "BLS":
        result = bls(keys, today.year, resume)
    else:
        response = requests.get(URLS[name], timeout=90)
        response.raise_for_status()
        raw = response.content
        if name.startswith("BEA "):
            result = nipa(raw, keys, name[-1])
        elif name in ("Fed H15", "Fed IORB"):
            result = fed_xml(
                raw, keys, "H15_data.xml" if name == "Fed H15" else "PRATES_data.xml"
            )
        elif name == "Fed G17":
            result = production(raw, keys)
        elif name == "Fed Z1":
            result = savings(raw)
        else:
            result = targets(raw, today)
    if set(result) != keys or not all(result.values()):
        raise ValueError(f"Incomplete {name} release")
    return result


def observations(agency, key, cache=None):
    name = feed(BY_KEY[agency, key])
    cache = {} if cache is None else cache
    if name not in cache:
        cache[name] = release(name)
    return sorted(cache[name][key].items())
