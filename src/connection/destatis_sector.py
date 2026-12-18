"""Direct P.52 observations from the Destatis annual sector accounts."""
from io import BytesIO
from urllib.parse import urljoin

import openpyxl
import requests

from .japan_cabinet import _Links

PAGE = 'https://www.destatis.de/EN/Themes/Economy/National-Accounts-Domestic-Product/Publications/Downloads-National-Accounts-Domestic-Product/sector-accounts-annual-results-xlsx-5812106.html'
KEY = "annual_inventories"
TITLE = "Changes in inventories (P.52), total economy, annual"


def parse(book):
    values = []
    for year in sorted(s for s in book.sheetnames if len(s) == 4 and s.isdigit()):
        rows = list(book[year].values)
        if (rows[1][0] != int(year) or rows[2][0] != "EUR bn"
                or rows[4][3] != "Total economy" or rows[7][3] != "S.1"):
            raise ValueError(f"Unexpected Destatis sector headings for {year}")
        matches = [r[3] for r in rows if len(r) >= 4 and r[0] == "P.52" and r[2] == "Changes in inventories"]
        if len(matches) != 1 or not isinstance(matches[0], (int, float)):
            raise ValueError(f"Missing or ambiguous P.52 for {year}")
        values.append((year, matches[0]))
    if not values or len(values) != int(values[-1][0]) - 1990 or values[0][0] != "1991":
        raise ValueError("Incomplete Destatis annual history")
    return values


def get_series(release_series):
    if release_series != KEY:
        raise ValueError("Unknown Destatis sector series")
    page = requests.get(PAGE, timeout=60)
    page.raise_for_status()
    links = _Links()
    links.feed(page.text)
    urls = {urljoin(PAGE, href) for href, _ in links.links
            if urljoin(PAGE, href).split("?")[0] == PAGE.removesuffix(".html") + ".xlsx"}
    if len(urls) != 1:
        raise ValueError("Expected one Destatis annual sector workbook")
    url = urls.pop()
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    book = openpyxl.load_workbook(BytesIO(response.content), read_only=True, data_only=True)
    try:
        return parse(book), dict(page=PAGE, workbook=url, sector="S.1", transaction="P.52", unit="EUR bn")
    finally:
        book.close()
