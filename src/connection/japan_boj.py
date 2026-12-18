"""Bank of Japan time-series API, uncollateralized overnight call rates."""
from datetime import datetime

import requests

URL = "https://www.stat-search.boj.or.jp/api/v1/getDataCode"


def observations(db, code):
    if (db, code) != ("FM01", "STRDCLUCON"):
        raise ValueError("Unsupported Bank of Japan rate")
    params = dict(format="json", lang="en", db=db, code=code)
    response = requests.get(URL, params=params, timeout=90)
    response.raise_for_status()
    body = response.json()
    if (body["STATUS"] != 200 or body["PARAMETER"]["DB"] != db
            or body["NEXTPOSITION"] is not None or len(body["RESULTSET"]) != 1):
        raise ValueError("Incomplete or unexpected BOJ result")
    series = body["RESULTSET"][0]
    if (series["SERIES_CODE"] != code or series["UNIT"] != "percent per annum"
            or series["FREQUENCY"] != "DAILY"):
        raise ValueError("Unexpected BOJ series, frequency or units")
    data = series["VALUES"]
    return [(datetime.strptime(str(day), "%Y%m%d").date(), value)
            for day, value in zip(data["SURVEY_DATES"], data["VALUES"], strict=True)]


def call_target(history, params):
    """Select the modern call target regime, preserving its initial range."""
    rows = []
    for row in history["observations"]:
        if row["date"] < "2024-03-21":
            continue
        if row["date"] < "2024-08-01" and row["value"] is not None:
            if row["value"] != 0.05:
                raise ValueError("BIS midpoint conflicts with March 2024 BOJ guideline")
            row = dict(row, value=None, lower_bound=0.0, upper_bound=0.1)
        rows.append(row)
    return dict(history, parameters={"agency": "bis", **params}, observations=rows)
