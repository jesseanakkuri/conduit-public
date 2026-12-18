"""JSON-compatible series discovery and downloads across connectors."""

from datetime import UTC, date, datetime
from itertools import batched, islice, product
from math import isfinite

import requests
from . import us_direct, publishers

from config.url_path import UK_SEARCH_URL
from .metadata import get_metadata as get_metadata
from . import pwt_capital, derived_accounts, eurostat_volume, destatis_sector, japan_cabinet, abs_release, istat_release, ssb_release, insee_release, statistik_at_sector
from . import censtatd_hk, singstat_sg, stats_nz_headline, stats_nz, statistik_at, ine_pt, cso_ie, eurostat, statfin, statbank_dk, pxweb, cbs_nl, destatis_de, ine_es, insee_fr, istat_it, australia_abs, canada_statcan, japan_estat, uk_ons, us_fred, swiss_fso, seco_ch, statbel_be, nbb_be, ecb, bis, oecd, imf


def _canadian_series(query, members):
    for cube in canada_statcan.search_timeseries(query):
        pid = cube["productId"]
        response = canada_statcan.get_cube_metadata([{"productId": pid}])[0]
        if response["status"] != "SUCCESS":
            raise ValueError(f"Statistics Canada could not load table {pid}")
        dims = sorted(response["object"]["dimension"], key=lambda d: d["dimensionPositionId"])
        if members.keys() - {d["dimensionNameEn"] for d in dims}:
            continue
        choices = []
        for dim in dims:
            name = members.get(dim["dimensionNameEn"])
            choices.append([m["memberId"] for m in dim["member"]
                            if name is None or m["memberNameEn"].casefold() == name.casefold()])
        for batch in batched(product(*choices), 50):
            candidates = []
            for ids in batch:
                coordinate = ".".join(map(str, (*ids, *([0] * (10 - len(ids))))))
                candidates.append({"productId": pid, "coordinate": coordinate})
            for result in canada_statcan.get_series_metadata(candidates):
                if result["status"] == "SUCCESS":
                    info = result["object"]
                    yield info["SeriesTitleEn"], {
                        "product_id": pid, "coordinate": info["coordinate"], "latest_n": 10000,
                    }


def _matches(agency, query, limit, members):
    if agency in publishers.NAMES or (agency in ("imf", "oecd") and not members):
        hits = list(publishers.matches(agency, query))
        if hits or agency in publishers.NAMES:
            yield from hits
            return
    if agency in us_direct.NAMES:
        yield from us_direct.matches(agency, query)
        return
    if agency == "japan_cabinet":
        if query in japan_cabinet.SERIES:
            yield japan_cabinet.SERIES[query]['title'], {'headline_series': query}
    elif agency == "censtatd":
        yield from censtatd_hk.search_timeseries(query, members)
    elif agency == "singstat":
        yield from singstat_sg.search_timeseries(query)
    elif agency == "stats_nz":
        if not members and query in stats_nz_headline.HEADLINES:
            spec, _, _ = stats_nz_headline.get_series(query)
            yield spec['title'], {'headline_series': query}
        else:
            yield stats_nz.series_parameters(query, members)
    elif agency == "statistik_at" and query in statistik_at_sector.SERIES and not members:
        yield statistik_at_sector.SERIES[query]["title"], {"release_series": query}
    elif agency == "statistik_at":
        if not {"time_column", "value_column"} <= members.keys():
            raise ValueError("Austria discovery requires time_column and value_column")
        dimensions = {k: v for k, v in members.items() if k not in ("time_column", "value_column", "frequency")}
        params = {"dataset_id": query, "time_column": members["time_column"], "value_column": members["value_column"], "dimensions": dimensions}
        if "frequency" in members: params["frequency"] = members["frequency"]
        title, _, _, _ = statistik_at.selection(**params)
        yield title, params
    elif agency == "ine_pt":
        title, _, _, _ = ine_pt.selection(query, members)
        yield title, {"code": query, "dimensions": members}
    elif agency == "cso_ie":
        title, _ = cso_ie.selection(query, members)
        yield title, {"matrix": query, "dimensions": members}
    elif agency == "imf":
        if not members:
            raise ValueError("IMF discovery requires a flow reference and dimension codes; use search_dataflows and get_dimensions")
        yield imf.series_parameters(query, members)
    elif agency == "oecd":
        if not members:
            raise ValueError("OECD discovery requires a flow reference and dimension codes; use search_dataflows and get_dimensions")
        yield oecd.series_parameters(query, members)
    elif agency == "bis":
        if not members:
            raise ValueError("BIS discovery requires a dataflow and dimension codes; use search_dataflows and get_dimensions")
        yield bis.series_parameters(query, members)
    elif agency == "ecb":
        if not members:
            raise ValueError("ECB discovery requires a dataflow and dimension codes; use search_dataflows and get_dimensions")
        yield ecb.series_parameters(query, members)
    elif agency == "nbb_be":
        if not members:
            raise ValueError("NBB discovery requires a flow reference and dimension codes; use search_dataflows and get_dimensions")
        yield nbb_be.series_parameters(query, members)
    elif agency == "statbel_be":
        if not {"time_column", "value_column"} <= members.keys():
            raise ValueError("be.STAT discovery requires a view ID and time_column and value_column; use get_facts to inspect columns")
        dimensions = {k: v for k, v in members.items() if k not in ("time_column", "value_column")}
        title, params, _, _, _ = statbel_be.selection(query, members["time_column"], members["value_column"], dimensions)
        yield title, params
    elif agency == "derived_accounts" and query == pwt_capital.KEY:
        yield pwt_capital.TITLE, {"recipe": query}
    elif agency == "derived_accounts":
        if query in derived_accounts.RECIPES:
            yield derived_accounts.describe(query)["name_from_provider"], {"recipe": query}
    elif agency == "eurostat_derived":
        if set(members) != {"geo"}:
            raise ValueError("Supply only the geo member")
        yield eurostat_volume.title(query, members["geo"]), {"concept": query, **members}
    elif agency == "eurostat":
        title, _ = eurostat.metadata(query, members)
        yield title, {"dataset_id": query, "dimensions": members}
    elif agency == "statfin":
        title, _, _ = statfin.selection(query, members)
        yield title, {"table_id": query, "dimensions": members}
    elif agency == "statbank_dk":
        title, _, _ = statbank_dk.selection(query, members)
        yield title, {"table_id": query, "dimensions": members}
    elif agency == "ssb" and query in ssb_release.SERIES and not members:
        yield ssb_release.SERIES[query]['title'], {'release_series': query}
    elif agency in ("scb", "ssb"):
        country = "SE" if agency == "scb" else "NO"
        title, _, _ = pxweb.selection(country, query, members)
        yield title, {"table_id": query, "dimensions": members}
    elif agency == "seco":
        yield from seco_ch.search_timeseries(query, members)
    elif agency == "swiss_fso":
        if not members:
            raise ValueError("Swiss FSO discovery requires a flow reference and dimension codes; use search_dataflows and get_dimensions")
        yield swiss_fso.series_parameters(query, members)
    elif agency == "cbs_nl":
        if "measure" not in members:
            raise ValueError("CBS discovery requires a table ID and members containing measure and all non-time dimension codes; use search_tables and get_properties")
        dimensions = {k: v for k, v in members.items() if k not in ("measure", "frequency")}
        title, params, _ = cbs_nl.selection(query, members["measure"], dimensions, members.get("frequency"))
        yield title, params
    elif agency == "istat_it" and query in istat_release.SERIES and not members:
        yield istat_release.SERIES[query]['title'], {'release_series': query}
    elif agency == "istat_it":
        if not members:
            raise ValueError("Istat discovery requires a dataflow and dimension codes; use search_dataflows, get_dimensions and get_codes")
        yield istat_it.series_parameters(query, members)
    elif agency == "insee_fr" and query in insee_release.SERIES and not members:
        yield insee_release.SERIES[query]["title"], {"release_series": query}
    elif agency == "insee_fr" and query.startswith("bdm:"):
        series_id = query.removeprefix("bdm:")
        payload = insee_fr.get_bdm_series(series_id)
        yield payload["series"].get("TITLE_EN") or payload["series"].get("TITLE_FR") or series_id, {
            "bdm_series_id": series_id,
        }
    elif agency == "insee_fr":
        row = insee_fr.get_metadata(query)
        yield insee_fr.label(row.get("title")) or query, {"series_id": query}
    elif agency == "ine_es":
        for row in ine_es.search_timeseries(query, limit):
            yield row["Nombre"], {"series_id": row["COD"]}
    elif agency == "destatis" and query == destatis_sector.KEY and not members:
        yield destatis_sector.TITLE, {"release_series": query}
    elif agency == "destatis":
        for row in destatis_de.search_timeseries(query, limit):
            yield row["Content"], {"series_id": row["Code"]}
    elif agency == "abs" and query in abs_release.SERIES and not members:
        yield abs_release.SERIES[query]['title'], {'release_series': query}
    elif agency == "abs":
        if not members:
            raise ValueError("ABS discovery requires a dataflow and dimension codes; use search_dataflows and get_dimensions")
        yield australia_abs.series_parameters(query, members)
    elif agency == "statcan":
        yield from _canadian_series(query, members)
    elif agency == "fred":
        for row in us_fred.search_timeseries(query)["seriess"]:
            yield row["title"], {"series_id": row["id"]}
    elif agency == "ons":
        response = requests.get(UK_SEARCH_URL, params={
            "q": query, "content_type": "timeseries", "limit": limit, "offset": 0,
        }, timeout=30)
        response.raise_for_status()
        for row in response.json().get("items", []):
            yield row["title"], {"uri": row["uri"]}
    elif agency == "estat":
        for indicator in japan_estat.search_master_list(query):
            for variant in indicator["CLASS"]:
                region = variant["RegionalRank"]
                if region["@code"] != "2":
                    continue
                cycle = variant["cycle"]
                seasonal = variant["IsSeasonal"]
                title = ", ".join([indicator["@name"], region["@name"], cycle["@name"], seasonal["@name"]])
                yield title, {"indicator_code": indicator["@code"], "cycle": cycle["@code"],
                              "regionalrank": region["@code"], "seasonal": seasonal["@code"]}
    else:
        raise ValueError(f"Unknown agency: {agency}")


def discover(agency, query, *, limit=10, members=None):
    """Return up to limit series. StatCan members map dimension names to member names."""
    if not query.strip() or not 1 <= limit <= 100:
        raise ValueError("Provide a nonempty query and a limit from 1 to 100")
    if members and agency not in ("censtatd", "stats_nz", "statistik_at", "ine_pt", "cso_ie", "imf", "oecd", "bis", "ecb", "nbb_be", "statbel_be", "statcan", "abs", "istat_it", "cbs_nl", "swiss_fso", "seco", "scb", "ssb", "statbank_dk", "statfin", "eurostat", "eurostat_derived"):
        raise ValueError("Dimension filters are not supported for this agency")
    return [
        {"agency": agency, "title": title, "parameters": {"agency": agency, **params}}
        for title, params in islice(_matches(agency, query, limit, members or {}), limit)
    ]


def _observations(agency, params):
    if "publisher_key" in params:
        return publishers.observations(agency, **params)
    if agency in us_direct.NAMES:
        return us_direct.observations(agency, **params)
    if agency == "japan_cabinet":
        return japan_cabinet.get_series(**params)[1]
    if agency == "censtatd":
        return censtatd_hk.selection(**params)[1]
    if agency == "singstat":
        return singstat_sg.get_series(**params)[2]
    if agency == "stats_nz":
        if 'headline_series' in params:
            return stats_nz_headline.get_series(**params)[1]
        _, _, rows = stats_nz.single_series(**params)
        return ((stats_nz.period_date(row["TIME_PERIOD"]), row["OBS_VALUE"]) for row in rows)
    if agency == "statistik_at":
        if "release_series" in params:
            return statistik_at_sector.get_series(**params)[1]
        return statistik_at.selection(**params)[2]
    if agency == "ine_pt":
        return ine_pt.selection(**params)[2]
    if agency == "cso_ie":
        return cso_ie.get_timeseries(**params)
    if agency == "imf":
        _, _, rows = imf.single_series(**params)
        return ((imf.period_date(row["TIME_PERIOD"]), row["OBS_VALUE"]) for row in rows)
    if agency == "oecd":
        _, _, rows = oecd.single_series(**params)
        return ((oecd.period_date(row["TIME_PERIOD"]), row["OBS_VALUE"]) for row in rows)
    if agency == "bis":
        _, _, rows = bis.single_series(**params)
        return ((bis.period_date(row["TIME_PERIOD"]), bis.observation_value(row)) for row in rows)
    if agency == "ecb":
        _, _, rows = ecb.single_series(**params)
        return ((ecb.period_date(row["TIME_PERIOD"]), row["OBS_VALUE"]) for row in rows)
    if agency == "nbb_be":
        _, _, rows = nbb_be.single_series(**params)
        return ((nbb_be.period_date(row["TIME_PERIOD"]), row["OBS_VALUE"]) for row in rows)
    if agency == "statbel_be":
        return statbel_be.get_timeseries(**params)
    if agency == "derived_accounts" and params.get("recipe") == pwt_capital.KEY:
        return pwt_capital.selection(**params)[0]
    if agency == "derived_accounts":
        return derived_accounts.selection(**params)[0]
    if agency == "eurostat_derived":
        return eurostat_volume.selection(**params)[0]
    if agency == "eurostat":
        return eurostat.get_timeseries(**params)
    if agency == "statfin":
        return statfin.get_timeseries(**params)
    if agency == "statbank_dk":
        return statbank_dk.get_timeseries(**params)
    if agency == "ssb" and 'release_series' in params:
        return ssb_release.get_series(**params)[1]
    if agency in ("scb", "ssb"):
        return pxweb.get_timeseries("SE" if agency == "scb" else "NO", **params)
    if agency == "seco":
        return seco_ch.get_timeseries(**params)
    if agency == "swiss_fso":
        _, _, rows = swiss_fso.single_series(**params)
        return ((swiss_fso.period_date(row["TIME_PERIOD"]), row["OBS_VALUE"]) for row in rows)
    if agency == "cbs_nl":
        return cbs_nl.get_timeseries(**params)
    if agency == "istat_it" and 'release_series' in params:
        return istat_release.get_series(**params)[1]
    if agency == "istat_it":
        return ((istat_it.period_date(row["TIME_PERIOD"]), row["OBS_VALUE"]) for row in istat_it.get_data(**params))
    if agency == "insee_fr":
        if "release_series" in params:
            return insee_release.get_series(**params)[1]
        if "bdm_series_id" in params:
            return insee_fr.get_bdm_timeseries(params["bdm_series_id"])
        if "dataset_id" in params:
            return insee_fr.dataset_series(**params)[1]
        return insee_fr.get_timeseries(**params)
    if agency == "ine_es":
        return ine_es.get_timeseries(**params)
    if agency == "destatis" and "release_series" in params:
        return destatis_sector.get_series(**params)[0]
    if agency == "destatis":
        return destatis_de.get_timeseries(**params)
    if agency == "abs" and 'release_series' in params:
        return abs_release.get_series(**params)[1]
    if agency == "abs":
        rows = australia_abs.get_data(**params)
        return ((australia_abs.period_date(row["TIME_PERIOD"]), row["OBS_VALUE"]) for row in rows)
    if agency == "fred":
        rows = us_fred.get_timeseries(params["series_id"])["observations"]
        return ((row["date"], row["value"]) for row in rows)
    if agency == "statcan":
        result = canada_statcan.get_data_from_cube([{
            "productId": params["product_id"], "coordinate": params["coordinate"],
            "latestN": params["latest_n"],
        }])[0]
        if result["status"] != "SUCCESS":
            raise ValueError(f"Statistics Canada download failed: {result['status']}")
        return ((row["refPer"], row["value"]) for row in result["object"]["vectorDataPoint"])
    if agency == "ons":
        data = uk_ons.get_timeseries_data(params["uri"])
    elif agency == "estat":
        data = japan_estat.get_data(**params, missing_value=None, include_metadata=False)
    else:
        raise ValueError(f"Unknown agency: {agency}")
    return zip(data["date"], data["value"], strict=True)


def download(agency, **parameters):
    """Download a discovery hit using download(**hit["parameters"])."""
    return normalize_download(agency, parameters, _observations(agency, parameters))


def normalize_download(agency, parameters, rows):
    """Package provider period/value pairs for the observation registry."""
    observations = []
    for period, raw in rows:
        if isinstance(period, date):
            period = period.strftime("%Y-%m-%d")
        elif len(period) == 4:
            period += "-01-01"
        elif len(period) == 7:
            period += "-01"
        period = date.fromisoformat(period).isoformat()
        value = None if raw in (None, "", ".", "..", "...", ":") else float(raw)
        if value is not None and not isfinite(value):
            raise ValueError(f"Non-finite observation at {period}")
        observations.append({"date": period, "value": value})
    observations.sort(key=lambda row: row["date"])
    return {"agency": agency, "parameters": {"agency": agency, **parameters}, "observations": observations,
            "downloaded_at": datetime.now(UTC).isoformat()}
