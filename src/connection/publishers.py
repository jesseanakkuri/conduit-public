"""Curated direct publisher releases for the second comparison cohort."""

import csv, io, json
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path
from zipfile import ZipFile
import requests
from openpyxl import load_workbook
from .us_direct import put, period, fed_xml

CONFIG = Path(__file__).resolve().parents[2] / "config"
ROUTES = json.loads((CONFIG / "phase2.json").read_text())
URLS = json.loads((CONFIG / "publisher_urls.json").read_text())
INDEX = {(s["agency"], s["key"]): s for s in ROUTES.values() if "agency" in s}
NAMES = {"world_bank": "World Bank", "census": "US Census Bureau"}


def matches(agency, query):
    for (a, key), s in INDEX.items():
        if a != agency or "fields" not in s:
            continue
        title = metadata(a, key)["name_from_provider"]
        if query.casefold() in (key.casefold(), s["code"].casefold()) or (
            agency in NAMES and query.casefold() in title.casefold()
        ):
            yield title, {"publisher_key": key}


def metadata(agency, publisher_key):
    s = INDEX[agency, publisher_key]
    fields = s["fields"]
    label = s.get("note", fields["concept"])
    return dict(
        **fields,
        series_id=publisher_key,
        name_from_provider=f"{label} ({publisher_key})",
        evidence=dict(
            native_key=publisher_key,
            source_url=URLS[s["feed"]],
            title_type="curated",
            review=s["review"],
        ),
    )


def reporting_date(label):
    year, n = label.split("-")
    return period(year, "Q" if n.startswith("Q") else "M", int(n.removeprefix("Q")))


def macro(feed, raw, key):
    out = {}
    if feed == "sales":
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        for sheet in book.worksheets:
            if not sheet.title.isdigit():
                continue
            adjusted = False
            for row in sheet.iter_rows(max_row=115, max_col=14, values_only=True):
                label = str(row[1]).strip().lower()
                if label.startswith("adjusted"):
                    adjusted = True
                if adjusted and label == "retail sales, total":
                    for m, v in enumerate(row[2:14], 1):
                        if isinstance(v, (float, int)):
                            put(out, date(int(sheet.title), m, 1), v)
                    break
        book.close()
    elif feed == "wb3":
        with ZipFile(io.BytesIO(raw)) as z:
            (name,) = [
                n for n in z.namelist() if n.startswith("API_") and n.endswith(".csv")
            ]
            lines = z.read(name).decode("utf-8-sig").splitlines()
            for r in csv.DictReader(lines[4:]):
                if (
                    r["Country Code"] == "HKG"
                    and r["Indicator Code"] == "SL.EMP.TOTL.SP.ZS"
                ):
                    for y, v in r.items():
                        if y and y.isdigit() and v:
                            put(out, date(int(y), 1, 1), float(v))
    elif feed == "imf2":
        for s in ET.fromstring(raw).iter():
            if [
                s.get(k)
                for k in "COUNTRY INDICATOR PRICE_TYPE S_ADJUSTMENT TYPE_OF_TRANSFORMATION FREQUENCY".split()
            ] == ["USA", "P51G", "Q", "SA", "XDC", "Q"]:
                for r in s:
                    if r.get("OBS_VALUE"):
                        put(
                            out,
                            reporting_date(r.attrib["TIME_PERIOD"]),
                            float(r.attrib["OBS_VALUE"]) / 1e6,
                        )
    else:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        headers = reader.fieldnames or []
        dims = headers[1 : headers.index("TIME_PERIOD")]
        for r in reader:
            if ".".join(r[k] for k in dims) == key and r["OBS_VALUE"]:
                if r.get("BASE_PER") and r["BASE_PER"] != "2015":
                    raise ValueError("Unexpected OECD base year")
                put(
                    out,
                    reporting_date(r["TIME_PERIOD"]),
                    float(r["OBS_VALUE"]) * 10 ** int(r["UNIT_MULT"] or 0),
                )
    return out


def rates(key, read):
    out = {}
    if key.startswith("Reverse Repo"):
        for r in json.loads(read("rrpd"))["repo"]["operations"]:
            if r.get("term") == "Overnight" and r["operationType"] == "Reverse Repo":
                for x in r["details"]:
                    if (
                        x["securityType"] == "Treasury"
                        and x.get("percentOfferingRate") is not None
                    ):
                        day = date.fromisoformat(r["operationDate"])
                        value = float(x["percentOfferingRate"])
                        if out.get(day) != value:
                            put(out, day, value)
        return out
    kind, field = key.split()[0].split(".")
    for feed in ("ny", "nyold") if kind == "EFFR" else ("ny",):
        for r in json.loads(read(feed))["refRates"]:
            if r["type"] == kind and r.get(field) is not None:
                put(out, date.fromisoformat(r["effectiveDate"]), float(r[field]))
    if not out:
        raise ValueError("Missing official rates")
    if kind == "EFFR":
        day = date(2002, 2, 18)
        if day not in out:
            k = "RIFSPFF_N.B"
            put(out, day, fed_xml(read("h15new"), {k}, "H15_data.xml")[k][day])
    if kind == "SOFRAI":
        col = ["index", "average30day", "average90day", "average180day"].index(
            field
        ) + 1
        book = load_workbook(
            io.BytesIO(read("hist.xlsx")), read_only=True, data_only=True
        )
        for row in book.active.iter_rows(min_row=5, max_col=5, values_only=True):
            if (
                isinstance(row[0], datetime)
                and row[0].date() < date(2020, 3, 2)
                and isinstance(row[col], (float, int))
                and row[0].date() not in out
            ):
                put(out, row[0].date(), row[col])
        book.close()
    return out


def observations(agency, publisher_key, *, cache=None):
    spec = INDEX[agency, publisher_key]
    cache = {} if cache is None else cache

    def read(feed):
        if feed not in cache:
            response = requests.get(URLS[feed].format(today=date.today()), timeout=90)
            response.raise_for_status()
            cache[feed] = response.content
        return cache[feed]

    feed = spec["feed"]
    out = (
        rates(publisher_key, read)
        if agency == "nyfed"
        else macro(feed, read(feed), publisher_key)
    )
    if not out:
        raise ValueError(f"No observations for {publisher_key}")
    return sorted(out.items())
