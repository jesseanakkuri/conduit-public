import json
import shlex
from datetime import datetime
from pathlib import Path

import requests

from config.data_path import SEARCH_DIR
from config.url_path import JAPAN_DATA_URL, JAPAN_SEARCH_URL


def get_master_list() -> dict:
    """
    Get the list of all series.
    """

    cube_master_list_url = JAPAN_SEARCH_URL

    response = requests.get(cube_master_list_url, timeout=60)
    response.raise_for_status()
    return response.json()


def save_master_list() -> Path:
    """
    Same as get series master list but save in a directory.
    """

    data = get_master_list()
    data_dir = SEARCH_DIR / "japan"
    with open(data_dir / "japan_master_list.json", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)

    print(f"Search result saved in {(data_dir)}")

    return data_dir


def search_master_list(query: str) -> list:
    data = get_master_list()
    rows = data["GET_META_INDICATOR_INF"]["METADATA_INF"]["CLASS_INF"]["CLASS_OBJ"]
    query = query.strip().lower()
    if not query:
        return [row["@name"] for row in rows]
    try:
        tokens = shlex.split(query)
    except ValueError:
        tokens = query.split()

    return [row for row in rows if all(token in row["@name"].lower() for token in tokens)]



def get_data(indicator_code: str, cycle: str, regionalrank: str, seasonal: str, *, missing_value=0.0, include_metadata=True):
    params = {
        "IndicatorCode": indicator_code,
        "Cycle": cycle,
        "RegionalRank": regionalrank,
    }

    timeseries_url = JAPAN_DATA_URL
    response = requests.get(timeseries_url, params=params)
    response = response.json()

    date = []
    value = []
    data = {}

    if include_metadata:
        for item in get_metadata(indicator_code, cycle, regionalrank)[
            "GET_META_INDICATOR_INF"
        ]["METADATA_INF"]["CLASS_INF"]["CLASS_OBJ"][0]["CLASS"]:
            if item["IsSeasonal"]["@code"] == seasonal:
                data["metadata"] = item

    data["Provider"] = "National Statistics Center"

    if cycle == "1":
        for item in response["GET_STATS"]["STATISTICAL_DATA"]["DATA_INF"]["DATA_OBJ"]:
            if item["VALUE"]["@isSeasonal"] == seasonal:
                date_object = datetime.strptime(
                    f"{item['VALUE']['@time'][0:4]}-{item['VALUE']['@time'][4:6]}-01",
                    "%Y-%m-%d",
                )
                date.append(date_object)
                if item["VALUE"]["$"] == "...":
                    value.append(missing_value)
                else:
                    value.append(float(item["VALUE"]["$"]))

    else:
        month = {"1Q": "01", "2Q": "04", "3Q": "07", "4Q": "10", "CY": "01", "FY": "01"}
        for item in response["GET_STATS"]["STATISTICAL_DATA"]["DATA_INF"]["DATA_OBJ"]:
            if item["VALUE"]["@isSeasonal"] == seasonal:
                date_object = datetime.strptime(
                    f"{item['VALUE']['@time'][0:4]}-{month[item['VALUE']['@time'][4:6]]}-01",
                    "%Y-%m-%d",
                )
                date.append(date_object)
                if item["VALUE"]["$"] == "...":
                    value.append(missing_value)
                else:
                    value.append(float(item["VALUE"]["$"]))

    data["date"] = date
    data["value"] = value
    return data


def get_metadata(indicator_code: str, cycle: str, regionalrank: str):
    params = {
        "IndicatorCode": indicator_code,
        "Cycle": cycle,
        "RegionalRank": regionalrank,
    }

    timeseries_url = JAPAN_SEARCH_URL
    response = requests.get(timeseries_url, params=params)
    response = response.json()
    return response


if __name__ == "__main__":
    data = get_data("0301010000010120110", cycle="3", regionalrank="2", seasonal="1")
    print(search_master_list("'gross domestic product quarterly'"))
