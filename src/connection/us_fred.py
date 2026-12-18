import os
from pathlib import Path

import requests  # type: ignore
from dotenv import load_dotenv

from config.url_path import US_FRED_SEARCH_URL, US_FRED_SERIES_URL


def _api_key() -> str:
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    key = os.getenv("FRED_API_KEY")
    if not key:
        raise RuntimeError("Set FRED_API_KEY in .env or the environment")
    return key


def search_timeseries(query: str) -> dict:
    """
    Search timeseries based on query.
    """

    params = {
        "search_text": query,
        "api_key": _api_key(),
        "file_type": "json",
    }

    response = requests.get(US_FRED_SEARCH_URL, params=params)

    return response.json()


def get_timeseries(query: str) -> dict:
    """
    Get series based on ID.
    """

    params = {
        "series_id": query,
        "api_key": _api_key(),
        "file_type": "json",
    }

    response = requests.get(US_FRED_SERIES_URL, params=params)

    return response.json()

def get_series_metadata(series_id: str) -> dict:
    response = requests.get(
        US_FRED_SERIES_URL.removesuffix("/observations"),
        params={"series_id": series_id, "api_key": _api_key(), "file_type": "json"},
        timeout=30,
    )
    if not response.ok:
        raise ValueError(f"FRED metadata request returned HTTP {response.status_code}")
    return response.json()["seriess"][0]
