from datetime import datetime

import requests

from config.harmonization import FREQUENCY_MAP, MONTH_MAP
from config.url_path import UK_DATA_URL, UK_SEARCH_URL


def search_timeseries(
    query: str, uri_prefix_option: int, limit: int, offset: int
) -> list:
    """
    The response will contain the total count of timeseries. The key
    items contains the list of timeseries. Each timeseries has an cdid, title,
    and uri.

    Accepts query, so the search query or words, uri prefix which is quite
    specific for the ONS, the options are numerous but the top level prefix are;

    /employmentandlabourmarket /economy /businessindustryandtrade
    /peoplepopulationandcommunity

    Fetches all matches from offset onward, requesting up to limit per page.
    """
    uri_prefix = 0
    match uri_prefix_option:
        case 0:
            uri_prefix = "/economy"
        case 1:
            uri_prefix = "/employmentandlabourmarket"
        case 2:
            uri_prefix = "/businessindustryandtrade"
        case 3:
            uri_prefix = "/peoplepopulationandcommunity"

    timeseries_list_url = UK_SEARCH_URL

    params = {
        "q": query,
        "uri_prefix": uri_prefix,
        "content_type": "timeseries",
        "limit": limit,
        "offset": offset,
    }

    response = requests.get(timeseries_list_url, params=params, timeout=30)

    first_page = response.json()
    timeseries_count = first_page["count"]
    print(f"Total timeseries: {timeseries_count}")

    page_items = first_page["items"]
    timeseries_list = list(page_items)
    while page_items and offset + len(timeseries_list) < timeseries_count:
        params["offset"] = offset + len(timeseries_list)
        response = requests.get(timeseries_list_url, params=params, timeout=30)
        page_items = response.json()["items"]
        timeseries_list.extend(page_items)

    return timeseries_list


def get_timeseries_metadata(uri: str) -> dict:
    """
    Get the timeseries based on the URI prefix.
    uri looks like this /economy/grossdomesticproductgdp/timeseries/ybha/pn2
    """
    timeseries_url = UK_DATA_URL
    response = requests.get(timeseries_url, params={"uri": uri}, timeout=30)
    response = response.json()

    frequencies = {"years", "quarters", "months"}
    data_frequencies = {k: response[k] for k in frequencies if k in response}

    max_key, max_value = max(data_frequencies.items(), key=lambda item: len(item[1]))

    data = {
        "frequency": f"{FREQUENCY_MAP[max_key]}",
        "description": response["description"],
    }

    return data


def get_timeseries_data(uri: str) -> dict:
    """
    Get the timeseries based on the URI prefix.
    uri looks like this /economy/grossdomesticproductgdp/timeseries/ybha/pn2
    """
    timeseries_url = UK_DATA_URL
    response = requests.get(timeseries_url, params={"uri": uri}, timeout=30)
    response = response.json()

    frequencies = {"years", "quarters", "months"}
    data_frequencies = {k: response[k] for k in frequencies if k in response}

    max_key, max_value = max(data_frequencies.items(), key=lambda item: len(item[1]))

    date = []
    value = []

    for item in max_value:
        value.append(item["value"])
        label = item.get("quarter") or item.get("month")
        month = MONTH_MAP[label] if label else "01"
        date.append(datetime.strptime(f"{item['year']}-{month}-01", "%Y-%m-%d"))

    data = {"date": date, "value": value}

    return data
