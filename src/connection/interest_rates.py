"""Official interest rates. Scope the shared file cache to one download batch."""
import csv
from datetime import date, datetime
import io
import re

import xlrd

from . import bonds, japan_boj
from .series import download as standard_download, normalize_download

BOE = ("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp"
       "?csv.x=yes&Datefrom=01/Jan/1970&Dateto=now&SeriesCodes=IUDBEDR,IUDSOIA,IUDZOS2&CSVF=TN&UsingCodes=Y")
RBA = bonds.RBA + "csv/f1-data.csv"
HIST = bonds.RBA + "xls-hist/f01dhist.xls"


def _f1(rows):
    header = next((row for row in rows if row and row[0] == "Series ID"), None)
    if not header:
        raise ValueError("Missing RBA F1 series codes")
    # Select the three relevant columns before parsing unrelated money rates.
    keys = ["FIRMMCRTD", "FIRMMCRID"]
    if "FIRMMCTRI" in header:
        keys.append("FIRMMCTRI")
    if any(header.count(k) != 1 for k in keys):
        raise ValueError("Ambiguous RBA F1 series")
    positions = [header.index(k) for k in keys]
    selected = [["Series ID", *keys]]
    bounds = {}
    for r in rows:
        if not r or not r[0]:
            continue
        row = [r[0], *(None if i >= len(r) or r[i] == "N/A" else r[i] for i in positions)]
        if isinstance(row[1], str) and re.fullmatch(r"\d+\.\d+ to \d+\.\d+", row[1]):
            day = r[0] if isinstance(r[0], date) else datetime.strptime(r[0], "%d-%b-%Y").date()
            bounds[day.isoformat()] = tuple(map(float, row[1].split(" to ")))
            row[1] = None
        selected.append(row)
    table = bonds._table(selected, "Series ID", "%d-%b-%Y")
    table["target_ranges"] = bounds
    return table


def _money_market(url):
    data = bonds._fetch(url)
    if url == HIST:
        book = xlrd.open_workbook(file_contents=data)
        sheet = book.sheet_by_name("Data")
        rows = [sheet.row_values(10)]
        for i in range(11, sheet.nrows):
            row = sheet.row_values(i)
            row[0] = xlrd.xldate_as_datetime(row[0], book.datemode).date()
            rows.append(row)
        return _f1(iter(rows))
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig")))
    if url == RBA:
        # The RBA omits empty trailing fields, including discontinued instruments.
        return _f1(rows)
    return bonds._table(rows, "DATE", "%d %b %Y")


def download(agency, *, cache=None, **params):
    if agency == "nyfed":
        from . import publishers
        return normalize_download(agency, params, publishers.observations(agency, cache=cache, **params))
    if agency == "fed":
        from . import us_direct
        return normalize_download(agency, params, us_direct.observations(agency, cache=cache, **params))
    if agency == "bis" and params.get("selection") == "boj_call_target":
        request = {k: v for k, v in params.items() if k != "selection"}
        if request != {"flow_id": "WS_CBPOL", "version": "1.0", "key": "D.JP"}:
            raise ValueError("Expected BIS Japan policy history")
        history = standard_download("bis", **request)
        # BIS reports the midpoint during the BOJ's March-July 2024 range.
        return japan_boj.call_target(history, params)
    if agency in ("bis", "fred", "ecb"):
        return standard_download(agency, **params)
    if agency == "boc":
        return bonds.download(agency, cache=cache, **params)
    bounds = {}
    if agency == "boj":
        rows = japan_boj.observations(**params)
    elif agency in ("boe", "rba"):
        if cache is None:
            cache = {}
        key = params["key"]

        def column(url):
            if url not in cache:
                cache[url] = _money_market(url)
            return cache[url][key]

        rows = column(BOE if agency == "boe" else RBA)
        if agency == "rba" and key != "FIRMMCTRI":
            rows = column(HIST) + rows
            if key == "FIRMMCRTD":
                bounds = cache[HIST]["target_ranges"]
        # Multi-series releases include dates outside each column's lifetime.
        valid = [i for i, (day, value) in enumerate(rows)
                 if value is not None or day.isoformat() in bounds]
        rows = rows[valid[0]:valid[-1]+1] if valid else []
    else:
        raise ValueError("Unknown interest rate provider")
    result = normalize_download(agency, params, rows)
    for row in result["observations"]:
        if row["date"] in bounds:
            row["lower_bound"], row["upper_bound"] = bounds[row["date"]]
    return result
