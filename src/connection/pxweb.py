"""PxWeb API v2 tables and single-series selections for SCB and SSB."""

import io
import json
import re
from datetime import date
from urllib.parse import quote

import pandas as pd
import requests

from config.url_path import PXWEB_BASE_URLS


class PxWebV2Client:
    BASE_URLS = PXWEB_BASE_URLS

    def __init__(self, country, lang="en"):
        country = country.upper()
        if country not in self.BASE_URLS:
            raise ValueError("Unsupported country; choose SE or NO")
        self.base_url = self.BASE_URLS[country]
        self.lang = lang
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "conduit-pxweb/1.0"})

    def _get(self, path, params, timeout=30):
        response = self.session.get(f"{self.base_url}/{path}", params=params, timeout=timeout)
        response.raise_for_status()
        return response

    def search_tables(self, query, page_size=10):
        return self._get("tables", {"query": query, "lang": self.lang, "pageSize": page_size}, 15).json()["tables"]

    def get_metadata(self, table_id):
        return self._get(f"tables/{quote(str(table_id), safe='')}/metadata", {"lang": self.lang}, 15).json()

    def _data(self, table_id, selections, output_format, extra=None):
        params = {"lang": self.lang, "outputFormat": output_format, **(extra or {})}
        for variable, values in selections.items():
            values = values if isinstance(values, list) else [values]
            # Commas inside a single code or expression need PxWeb's brackets.
            params[f"valueCodes[{variable}]"] = ",".join(
                f"[{v}]" if "," in str(v) and not (str(v).startswith('[') and str(v).endswith(']')) else str(v)
                for v in values)
        return self._get(f"tables/{quote(str(table_id), safe='')}/data", params)

    def get_jsonstat2(self, table_id, selections):
        return self._data(table_id, selections, "json-stat2").json()

    def get_dataframe(self, table_id, selections):
        metadata = self.get_metadata(table_id)
        response = self._data(table_id, selections, "csv", {"outputFormatParams": "separatorsemicolon,usecodes"})
        # Dimension codes can be numeric-looking identifiers such as region 00.
        dtypes = {variable: "string" for variable in metadata["id"]}
        return pd.read_csv(io.StringIO(response.text), sep=";", dtype=dtypes)


def selection(country, table_id, dimensions):
    meta = PxWebV2Client(country).get_metadata(table_id)
    times = meta.get("role", {}).get("time", [])
    if len(times) != 1 or not isinstance(dimensions, dict):
        raise ValueError("PxWeb table must have exactly one time dimension")
    time = times[0]
    if set(dimensions) != set(meta["id"]) - {time}:
        raise ValueError("Select one code for every non-time dimension")
    labels = []
    for key in meta["id"]:
        if key == time:
            continue
        code = dimensions[key]
        category = meta["dimension"][key]["category"]
        if not isinstance(code, str) or code not in category["index"]:
            raise ValueError(f"Unknown code {code!r} for {key}")
        labels.append(category.get("label", {}).get(code, code))
    return " · ".join([meta.get("label", table_id), *labels]), meta, time


def period_date(period):
    # CSO Ireland also publishes month labels such as "1996 November".
    if re.fullmatch(r"\d{4} [A-Za-z]+", period):
        from .statbel_be import period_date as parse_period
        year, month = period.split()
        return parse_period(f"{month} {year}")[0]
    match = re.fullmatch(r"(\d{4})(?:M(0[1-9]|1[0-2])|(?:K|Q)([1-4])|-(0[1-9]|1[0-2]))?", period)
    if not match:
        raise ValueError(f"Unsupported PxWeb period: {period!r}")
    month = int(match[2] or match[4] or (3 * (int(match[3]) - 1) + 1 if match[3] else 1))
    return date(int(match[1]), month, 1).isoformat()


def get_timeseries(country, table_id, dimensions):
    _, _, time = selection(country, table_id, dimensions)
    data = PxWebV2Client(country).get_jsonstat2(table_id, {**dimensions, time: "*"})
    ids, sizes = data["id"], data["size"]
    if set(ids) != set(dimensions) | {time} or len(ids) != len(sizes):
        raise ValueError("Unexpected PxWeb dimensions")
    for key, size in zip(ids, sizes, strict=True):
        index = data["dimension"][key]["category"]["index"]
        if len(index) != size or (key != time and (size != 1 or dimensions[key] not in index)):
            raise ValueError("PxWeb response does not match selected series")
    index = data["dimension"][time]["category"]["index"]
    periods = sorted(index, key=index.get) if isinstance(index, dict) else index
    values = data["value"]
    if isinstance(values, list) and len(values) != len(periods):
        raise ValueError("Unexpected PxWeb observation count")
    rows, seen, frequencies = [], set(), set()
    for i, period in enumerate(periods):
        day = period_date(period)
        freq = "annual" if len(period) == 4 else "quarterly" if re.search(r"[KQ]", period) else "monthly"
        frequencies.add(freq)
        if day in seen:
            raise ValueError("Duplicate PxWeb period")
        seen.add(day)
        value = values.get(str(i)) if isinstance(values, dict) else values[i]
        rows.append((day, value))
    if len(frequencies) > 1:
        raise ValueError("PxWeb series contains mixed frequencies")
    return rows


def identifier(table_id, dimensions):
    return table_id + ":" + json.dumps(dimensions, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
