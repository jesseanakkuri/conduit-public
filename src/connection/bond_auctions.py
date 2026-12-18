"""Weekly debt-office reports. Accept extracted report text when direct access is unavailable."""
import io
import re
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urlsplit

import requests
from pypdf import PdfReader

from .series import normalize_download

AFT = "https://www.aft.gouv.fr/en/dernieres-adjudications"
DMO = "https://www.dmo.gov.uk/umbraco/surface/PDFReport/GetDataExport?parameters=%26Tender+Date%3D{date}&reportCode=D2.2A"


class _Table(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("tr", "td", "th"):
            self.parts.append("\n" if tag == "tr" else " | ")

    def handle_data(self, data):
        self.parts.append(" ".join(data.split()))


def latest(agency):
    today = date.today()
    friday = today - timedelta(days=(today.weekday() - 4) % 7)
    url = AFT if agency == "aft" else DMO.format(date=friday.strftime("%d/%m/%Y").replace("/", "%2F"))
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    if agency == "dmo":
        if not response.content.startswith(b"%PDF"):
            raise ValueError("DMO did not return a PDF. Supply extracted tender reports.")
        text = PdfReader(io.BytesIO(response.content)).pages[0].extract_text()
    else:
        table = _Table()
        table.feed(response.content.decode("utf-8"))
        text = "".join(table.parts)
    return {url: text}


def _btf(text, months):
    for group in re.split(r"(?=^[^\n]*?BTF 3 month)", text, flags=re.M | re.I):
        lines = group.splitlines()
        if not lines or "BTF 3 month" not in lines[0]:
            continue
        def fields(label, pattern):
            line = next((line for line in lines if label in line), "")
            return re.findall(pattern, line)

        terms = fields("BTF", r"BTF (\d+) month")
        days = fields("Auction date", r"\d{2}/\d{2}/\d{4}")
        weeks = fields("Issue ", r"(\d+) weeks?")
        rates = fields("Weighted average rate", r"(-?\d+\.\d+)\s*%")
        if len(set(days)) != 1 or len({len(x) for x in (terms, days, weeks, rates)}) != 1:
            raise ValueError("Unexpected AFT table")
        candidates = [(abs(int(w) - 52 * months // 12), rate)
                      for term, w, rate in zip(terms, weeks, rates, strict=True) if int(term) == months]
        if candidates:
            nearest = min(candidates)[0]
            choice, = [rate for distance, rate in candidates if distance == nearest]
            yield datetime.strptime(days[0], "%d/%m/%Y").date(), choice


def _tender(text, months):
    end = re.search(r"FOR WEEK ENDING\s+(\d+\s+\w+\s+\d{4})", text, re.I)
    if not end:
        raise ValueError("Missing DMO tender date")
    day = datetime.strptime(end[1], "%d %B %Y").date()
    sections = re.split(r"\b([136])\s+Months?\s+Treasury Bill", text, flags=re.I)
    for term, section in zip(sections[1::2], sections[2::2], strict=True):
        if int(term) == months:
            rates = re.findall(r"Average Yield[\s|]*(-?\d+\.\d+)", section, re.I)
            if rates:
                value, = rates
                yield day, value


def download(agency, months, cache, reports):
    if reports is None:
        if agency not in cache:
            cache[agency] = latest(agency)
        reports = cache[agency]
    parse = _btf if agency == "aft" else _tender
    host = urlsplit(AFT if agency == "aft" else DMO).hostname
    rows = []
    sources = {}
    for url, text in reports.items():
        if urlsplit(url).hostname != host or urlsplit(url).scheme != "https":
            raise ValueError("Unexpected debt office URL")
        for day, value in parse(text, months):
            rows.append((day, value))
            sources[day.isoformat()] = url
    if not rows:
        raise ValueError("No matching bill auctions in supplied reports")
    result = normalize_download(agency, {"months": months}, rows)
    for row in result["observations"]:
        row["source_url"] = sources[row["date"]]
    return result
