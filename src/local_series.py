"""Discover registered series and read their stored metadata and observations."""

import re
from contextlib import closing
from difflib import SequenceMatcher

from config.harmonization import list_values, resolve_fields
from src.database import DESCRIPTORS, get_record, open_registry


def _words(value):
    return re.findall(r"[^\W_]+", value.casefold())


def _match_score(query, record):
    fields = [record["series_id"], record["name_from_provider"]]
    fields.extend(str(record.get(field) or "") for field in sorted(DESCRIPTORS))
    concept = record.get("concept")
    if concept:
        fields.extend(list_values("concept").get(concept, []))
    searchable = " ".join(fields).casefold()
    query_words = _words(query)
    searchable_words = _words(searchable)
    scores = []
    for word in query_words:
        if word in searchable:
            scores.append(1.0)
            continue
        best = max((SequenceMatcher(None, word, item).ratio()
                    for item in searchable_words if len(word) >= 4 and len(item) >= 4),
                   default=0.0)
        if best < 0.8:
            return None
        scores.append(best)
    return sum(scores) / len(scores)


def discover_local(agency, query, *, limit=10, members=None):
    """Search saved series using provider, text and optional metadata field filters.

    The signature matches the live discover function. The members mapping filters
    canonical metadata fields, such as geography or frequency. Results include the
    saved metadata and local parameters accepted by get_metadata_local and
    get_observations_local.
    """
    if not query.strip() or not 1 <= limit <= 100:
        raise ValueError("Provide a nonempty query and a limit from 1 to 100")
    provider = resolve_fields({"provider": agency})["provider"]
    filters = members or {}
    if filters.keys() - DESCRIPTORS:
        raise ValueError(f"Unsupported metadata filters: {filters.keys() - DESCRIPTORS}")
    filters = resolve_fields(filters)
    with closing(open_registry()) as connection:
        ids = connection.execute(
            "SELECT series_id FROM series_metadata WHERE provider = ? ORDER BY series_id",
            [provider],
        ).fetchall()
        matches = []
        for (series_id,) in ids:
            record = get_record(connection, series_id)
            if any(record[field] != value for field, value in filters.items()):
                continue
            score = _match_score(query, record)
            if score is not None:
                matches.append((score, record))
    matches.sort(key=lambda item: (-item[0], item[1]["series_id"]))
    return [
        {"agency": provider, "title": record["name_from_provider"],
         "parameters": {"series_id": record["series_id"]}, "metadata": record}
        for _, record in matches[:limit]
    ]


def get_metadata_local(series_id):
    """Return the saved metadata for a registry series ID, or raise KeyError."""
    with closing(open_registry()) as connection:
        return get_record(connection, series_id)


def get_observations_local(series_id):
    """Return saved observations in date order without contacting the provider."""
    with closing(open_registry()) as connection:
        record = get_record(connection, series_id)
        rows = connection.execute(
            "SELECT date, value FROM observations WHERE series_id = ? ORDER BY date",
            [series_id],
        ).fetchall()
    return {"series_id": series_id, "agency": record["provider"],
            "parameters": record["identifier_to_api"],
            "observations": [{"date": day.isoformat(), "value": value} for day, value in rows],
            "downloaded_at": record["last_downloaded"]}
