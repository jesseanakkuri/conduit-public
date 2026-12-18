"""Spain INE Tempus operation catalogue, series metadata, and observations."""

import re
from datetime import datetime, UTC
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

from config.url_path import INE_API_URL


def _request(function, *identifiers, **params):
    path = "/".join(quote(str(part), safe="") for part in (function, *identifiers))
    try:
        response = requests.get(f"{INE_API_URL}/EN/{path}", params=params, timeout=60)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"INE {function} request failed") from exc


def _pages(function, *identifiers, **params):
    page = 1
    while True:
        rows = _request(function, *identifiers, page=page, **params)
        if not isinstance(rows, list):
            raise ValueError(f"Unexpected INE {function} catalogue response")
        yield from rows
        if len(rows) < 500:
            break
        page += 1


def search_operations(query):
    """Find operations by case-insensitive name or operation code."""
    words = query.casefold().split()
    return [row for row in _pages("OPERACIONES_DISPONIBLES")
            if all(word in " ".join(str(v) for v in row.values() if v is not None).casefold()
                   for word in words)]


def list_timeseries(operation):
    """Iterate series in an operation; large operations can have many pages."""
    # SERIES_OPERACION accepts the operation's numeric Id, even though the
    # public catalogue exposes human-readable codes such as CTNFSI.  Passing
    # those codes directly can return a successful but empty response.
    if isinstance(operation, str) and not operation.isdigit():
        matches = [row for row in search_operations(operation)
                   if str(row.get('Codigo', '')).casefold() == operation.casefold()]
        if len(matches) > 1:
            # INE can reuse an operation code for an archived explicitly
            # base-dated version and a current version without a base in its
            # title. Only resolve that case when it leaves a unique choice.
            current = [row for row in matches if not re.search(r'\bbase\s+\d{4}\b', (row.get('Nombre') or ''), re.I)]
            if len(current) == 1:
                matches = current
        if len(matches) != 1:
            raise ValueError(f'INE operation code not found or ambiguous: {operation}')
        operation = matches[0]['Id']
    yield from _pages("SERIES_OPERACION", operation)


def get_metadata(series_id):
    row = _request("SERIE", series_id, det=2, tip="AM")
    if not isinstance(row, dict) or not row.get("Nombre"):
        raise ValueError(f"INE series not found: {series_id}")
    return row


def search_timeseries(query, limit=10):
    """Look up a series code or list the first series for an operation code."""
    if re.fullmatch(r"[A-Za-z]+\d+", query):
        row = get_metadata(query)
        return [row]
    result = []
    for row in list_timeseries(query):
        result.append(row)
        if len(result) >= limit:
            break
    return result


def get_timeseries(series_id):
    payload = _request("DATOS_SERIE", series_id, date=":")
    if not isinstance(payload, dict) or not isinstance(payload.get("Data"), list):
        raise ValueError(f"Unexpected INE data response for {series_id}")
    rows = []
    for item in payload["Data"]:
        timestamp = item.get("Fecha")
        if not isinstance(timestamp, (int, float)) or isinstance(timestamp, bool):
            raise ValueError(f"Unsupported INE observation date: {timestamp!r}")
        # INE timestamps encode local midnight in Spain, including daylight saving.
        period = datetime.fromtimestamp(timestamp / 1000, UTC).astimezone(ZoneInfo("Europe/Madrid")).date()
        rows.append((period.isoformat(), item.get("Valor")))
    return rows
