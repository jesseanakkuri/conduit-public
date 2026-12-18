"""Sovereign yield source adapters. A cache belongs to one refresh batch."""
import csv
import io
import json
import re
import subprocess
import zipfile
from datetime import date, datetime

import requests
import xlrd
from python_calamine import CalamineWorkbook

from .series import download as standard_download, normalize_download

BOC = "https://www.bankofcanada.ca/"
MOF = "https://www.mof.go.jp/english/policy/jgbs/"
RBA = "https://www.rba.gov.au/statistics/tables/"
URLS = {
    "boc_zero": BOC + "stats/results/csv?lookupPage=lookup_yield_curve.php&startRange=1986-01-01&searchRange=all",
    "boc": BOC + "valet/observations/{key}/json",
    "bundesbank": "https://api.statistiken.bundesbank.de/rest/data/BBSIS/{key}?format=csv",
    "bdf": "https://webstat.banque-france.fr/export/csv-columns/fr/selection/5385693",
    "mof_history": MOF + "reference/interest_rate/historical/jgbcme_all.csv",
    "mof": MOF + "reference/interest_rate/jgbcme.csv",
    "mof_bills": MOF + "auction/past_auction_results/Auction_Results_for_T-bills.xls",
    "boe": "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/glcnominalddata.zip",
    "rba_history": RBA + "xls-hist/zcr-analytical-series-hist-1992-2016.xls",
    "rba": RBA + "csv/f17-yields.csv",
}


def _fetch(url):
    if url.startswith("https://www.bankofengland.co.uk/"):
        return subprocess.run(["curl", "-fsSL", "--max-time", "150", url],
                              stdout=subprocess.PIPE, check=True).stdout
    response = requests.get(url, timeout=120)
    response.raise_for_status()
    return response.content


def _table(rows, marker, date_format="%Y-%m-%d", scale=1):
    rows = iter(rows)
    header = next((r for r in rows if r and r[0] == marker), None)
    if not header:
        raise ValueError(f"Missing {marker} header")
    keys = [k for k in header[1:] if k not in ("", None)]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate maturity columns")
    columns = {}
    seen = set()
    for row in rows:
        if not row or not row[0]:
            continue
        day = row[0]
        if isinstance(day, str):
            day = datetime.strptime(day, date_format).date()
        if not isinstance(day, date) or day in seen or len(row) < len(header):
            raise ValueError(f"Invalid or duplicate curve row at {day}")
        seen.add(day)
        for key, value in zip(header[1:], row[1:]):
            if key in ("", None):
                continue
            if value in ("", "-", "na", ".", None):
                value = None
            elif isinstance(value, str):
                value = float(value.replace(",", "."))
            columns.setdefault(key, []).append((day, None if value is None else value * scale))
    return columns


def _uk(data):
    result = {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for path in archive.namelist():
            if not path.endswith(".xlsx"):
                continue
            book = CalamineWorkbook.from_filelike(io.BytesIO(archive.read(path)))
            name, = [n for n in book.sheet_names if n.lower().endswith("spot curve")]
            rows = book.get_sheet_by_name(name).to_python()
            if rows[3][0].strip().lower() != "years:":
                raise ValueError("Unexpected gilt maturity units")
            for key, values in _table([rows[3], *rows[5:]], rows[3][0]).items():
                result.setdefault(str(float(key)), []).extend(values)
    return result


def _excel(data, agency):
    book = xlrd.open_workbook(file_contents=data)
    def day(raw):
        return xlrd.xldate_as_datetime(raw, book.datemode).date()

    if agency == "rba_history":
        sheet = book.sheet_by_name("Yields")
        rows = ([day(sheet.cell_value(i, 0)), *sheet.row_values(i)[1:]]
                for i in range(11, sheet.nrows))
        return _table([sheet.row_values(10), *rows], "Mnemonic")

    result = {}
    for sheet in book.sheets():
        if sheet.cell_value(2, 2) != "Auction Date" or sheet.cell_value(2, 9) != "Yield at the Average Price(%)":
            raise ValueError("Unexpected MOF auction columns")
        for i in range(3, sheet.nrows):
            row = sheet.row_values(i)
            result.setdefault(row[1], []).append((day(row[2]), row[9]))
    return result


def _read(agency, key):
    data = _fetch(URLS[agency].format(key=key))
    if agency == "boe":
        return _uk(data)
    if agency in ("mof_bills", "rba_history"):
        return _excel(data, agency)
    if agency == "boc":
        body = json.loads(data)
        if list(body["seriesDetail"]) != [key]:
            raise ValueError("Unexpected Valet series")
        return {key: [(r["d"], r[key]["v"]) for r in body["observations"]]}

    rows = csv.reader(io.StringIO(data.decode("cp932" if agency == "mof" else "utf-8-sig")), skipinitialspace=True,
                      delimiter=";" if agency in ("bdf", "bundesbank") else ",")
    if agency == "bundesbank":
        header = next(rows)
        if header[1] != "BBSIS." + key:
            raise ValueError("Unexpected Bundesbank selection")
        return {key: [(r[0], r[1].replace(",", ".")) for r in rows
                      if r and re.fullmatch(r"\d{4}-\d\d-\d\d", r[0])]}
    if agency == "bdf":
        return _table((r for r in rows if r and (r[0] == "Code série :" or r[0][:1].isdigit())), "Code série :")
    if agency == "rba":
        return _table(rows, "Series ID", "%d-%b-%Y")
    if agency == "boc_zero":
        return _table(rows, "Date", scale=100)
    return _table((r for r in rows if r and not r[0].strip().startswith("※")), "Date", "%Y/%m/%d")


def download(agency, *, cache=None, reports=None, **params):
    if agency == "fed":
        from . import us_direct
        return normalize_download(agency, params, us_direct.observations(agency, cache=cache, **params))
    if agency in ("aft", "dmo"):
        from . import bond_auctions
        return bond_auctions.download(agency, params["months"], {} if cache is None else cache, reports)
    if agency in ("fred", "ecb"):
        return standard_download(agency, **params)
    key = params["key"]
    cache = {} if cache is None else cache

    def column(source):
        url = URLS[source].format(key=key)
        if url not in cache:
            cache[url] = _read(source, key)
        return cache[url][key]

    rows = column(agency)
    if agency in ("mof", "rba"):
        # Current releases can overlap the archive and supersede it.
        rows = dict(column(agency + "_history") + rows).items()
    return normalize_download(agency, params, rows)
