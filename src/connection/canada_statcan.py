import json
import shlex
from pathlib import Path

import requests  # type: ignore

from config.data_path import SEARCH_DIR
from config.url_path import (
    CANADA_CODE_DEFINITIONS_URL,
    CANADA_CUBE_METADATA_URL,
    CANADA_DATA_URL,
    CANADA_SEARCH_URL,
    CANADA_SERIES_METADATA_URL,
)


def get_cube_master_list() -> dict:
    """
    Get the list of all cubes. Cubes are basically datasets. Each cube has a
    unique productId. The productId is used to get the metadata and data for
    that cube. Cubes are not specific time series, but they are the collection
    of time series. You can get the specific time series within that cube by
    specifying the coordinates.
    """

    cube_master_list_url = CANADA_SEARCH_URL

    response = requests.get(cube_master_list_url, timeout=60)
    response.raise_for_status()
    return response.json()


def get_cube_metadata(product_ids: list) -> dict:
    """
    Get the metadata for specific cubes. To do batch requests, you can send a
    list of productIds in the payload. The response will contain the metadata
    for all the cubes specified in the payload. Top level keys are status and
    object. Within object, the keys are productId, cubeTitleEn, cubeTitleFr,
    cubeStartDate, cubeEndDate, cubeFrequency, cubeLastUpdated, frequencyCode,
    nbSeriesCube, nbDatapointsCube, releaseTime, archiveStatusCode, subjectCode,
    dimension The dimnension key contains the list of dimensions.

    Each dimension has dimensionPositionId, dimensionNameEn, dimensionNameFr,
    hasUom, and members. Members have memberId, memberNameEn, memberNameFr,
    vintage, geoLevel, and memberUomCode.

    payload = [{"productId": 10100006},]
    """

    cube_metadata_url = CANADA_CUBE_METADATA_URL

    response = requests.post(cube_metadata_url, json=product_ids)

    return response.json()


def get_series_metadata(payload: list) -> dict:
    """
    Get the metadata for specific series within a cube. The coordinate is the
    specific series within the cube. Coordinates are filters for the data.
    Will return frequencyCode, scalarFactorCode, SeriesTitleEn, memberUomCode.

    payload = [
    {"productId": 36100104, "coordinate": "1.2.1.1.0.0.0.0.0.0"},
    {"productId": 10100006, "coordinate": "1.1.1.0.0.0.0.0.0.0"},
    ]
    """

    series_metadata_url = CANADA_SERIES_METADATA_URL

    response = requests.post(series_metadata_url, json=payload)

    return response.json()


def get_data_from_cube(payload: list) -> dict:
    """
    Get the data from specific cube with specific coordinates. The coordinates
    are the filters for the data. This can be done in batches. Just need
    productId, coordinate, and latestN in the payload.

    payload = [
        {"productId": 36100104, "coordinate": "1.2.1.1.0.0.0.0.0.0", "latestN": 1},
        {"productId": 10100006, "coordinate": "1.1.1.0.0.0.0.0.0.0", "latestN": 1},
    ]
    """

    data_url = CANADA_DATA_URL

    response = requests.post(data_url, json=payload)

    return response.json()


def get_code_definitions() -> dict:
    """
    Get the code definitions. The code definitions are the list of codes and
    their descriptions. The codes are used in the metadata and data. The
    codes are not specific to a cube, but they are used in the metadata and
    data for all cubes. The codes are used to describe the dimensions and
    members. The codes are also used to describe the frequency, scalar factor,
    and unit of measure.
    """

    code_definitions_url = CANADA_CODE_DEFINITIONS_URL

    response = requests.get(code_definitions_url)

    return response.json()


def save_cube_master_list() -> Path:
    """
    Same as get cube master list but save in a directory.
    """

    data = get_cube_master_list()
    data_dir = SEARCH_DIR / "canada"
    with open(data_dir / "canada_cube_master_list.json", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)

    print(f"Search result saved in {(data_dir)}")

    return data_dir


def search_timeseries(query: str) -> list:
    """
    Search list of cubes from its titles. Will return the cube details.
    Use the productId to further query the cubes, by getting its metadata.
    """
    rows = get_cube_master_list()
    query = query.strip().lower()
    if not query:
        return [row["cubeTitleEn"] for row in rows]
    try:
        tokens = shlex.split(query)
    except ValueError:
        tokens = query.split()

    return [row for row in rows if all(token in row["cubeTitleEn"].lower() for token in tokens)]
