"""Official monetary policy, funding benchmarks, realized averages and indices."""
import json
from datetime import date, datetime
from math import isfinite

from config.harmonization import harmonize_metadata
from src.connection import interest_rates as feeds

SCHEMA = """
CREATE TABLE IF NOT EXISTS interest_rate_metadata (
    series_id VARCHAR PRIMARY KEY, collection VARCHAR NOT NULL,
    geography VARCHAR NOT NULL, currency VARCHAR NOT NULL, provider VARCHAR NOT NULL,
    benchmark VARCHAR NOT NULL, tenor VARCHAR, secured BOOLEAN, collateral_type VARCHAR,
    rate_construction VARCHAR NOT NULL, compounding VARCHAR, looking_direction VARCHAR,
    day_count_convention VARCHAR, frequency VARCHAR NOT NULL, unit VARCHAR NOT NULL,
    definition VARCHAR NOT NULL, methodology VARCHAR NOT NULL, source_url VARCHAR NOT NULL,
    notes VARCHAR, identifier_to_api JSON NOT NULL,
    last_downloaded TIMESTAMPTZ, last_date DATE, last_value DOUBLE
);
CREATE TABLE IF NOT EXISTS interest_rate_observation (
    series_id VARCHAR REFERENCES interest_rate_metadata(series_id),
    date DATE, value DOUBLE CHECK (isfinite(value)), publication_date DATE,
    lower_bound DOUBLE, upper_bound DOUBLE,
    CHECK ((lower_bound IS NULL AND upper_bound IS NULL) OR
           (value IS NULL AND lower_bound IS NOT NULL AND upper_bound IS NOT NULL
            AND isfinite(lower_bound) AND isfinite(upper_bound) AND lower_bound <= upper_bound)),
    PRIMARY KEY (series_id, date)
);
"""

CURRENCY = dict(CA="CAD", US="USD", XM="EUR", DE="DEM", FR="FRF", GB="GBP", JP="JPY", AU="AUD")
BANK = {"CA": "Bank of Canada", "US": "Federal Reserve", "XM": "European Central Bank",
        "GB": "Bank of England", "JP": "Bank of Japan", "AU": "Reserve Bank of Australia"}
POLICY = {
    "CA": "Bank Rate before June 1994, then overnight target.",
    "DE": "Historical German policy instrument through December 1998. Use XM from January 1999.",
    "FR": "Historical French policy instrument through December 1998. Use XM from January 1999.",
    "XM": "Common euro area policy rate including France and Germany. Main refinancing rate until 17 September 2024, then deposit facility.",
    "US": "Effective federal funds rate through 18 December 1985, then target or target range midpoint.",
    "JP": "Follows BOJ regime changes including negative rates and the overnight call target from March 2024.",
    "GB": "Successive UK instruments including the repo rate from May 1997 and official Bank Rate from August 2006.",
    "AU": "Australian monetary policy history including the cash rate target under the modern framework.",
}
NY = "https://www.newyorkfed.org/markets/reference-rates"
EST = "https://www.ecb.europa.eu/stats/financial_markets_and_interest_rates/euro_short-term_rate/html/eurostr_overview.en.html"
SONIA = "https://www.bankofengland.co.uk/markets/sonia-benchmark/sonia-key-features-and-policies"
CORRA = "https://www.bankofcanada.ca/rates/interest-rates/corra/"
CASH = "https://www.rba.gov.au/mkt-operations/resources/cash-rate-methodology/"


def _ecb(flow, key):
    return dict(agency="ecb", flow_id=flow, version="1.0", key=key)


def _fred(code):
    return dict(agency="fred", series_id=code)


def direct_definitions():
    """Federal Reserve counterparts for the US selections, with distinct IDs."""
    from src.connection.us_direct import ROUTES, URLS
    for record in definitions():
        spec = ROUTES.get(record["series_id"])
        if spec and spec["agency"] == "fed":
            yield dict(record, series_id=record["series_id"].replace(".fred.", ".fed."),
                       provider="fed", source_url=URLS[spec["feed"]],
                       identifier_to_api={"agency": "fed", "key": spec["key"]})


def phase2_definitions():
    """New York Fed counterparts with independent replay keys."""
    from src.connection.publishers import ROUTES, URLS
    for record in definitions():
        spec = ROUTES.get(record["series_id"], {})
        if spec.get("agency") == "nyfed":
            note = "New York Fed market operations and reference rates."
            if spec["key"].startswith("SOFRAI"):
                note = "Includes indicative NY Fed history before March 2, 2020."
            elif spec["code"] == "EFFR":
                note = "Federal Reserve H.15 supplements February 18, 2002."
            yield dict(record, series_id=record["series_id"].replace(".fred.", ".nyfed."),
                       provider="nyfed", source_url=URLS[spec["feed"]].format(today=date.today()),
                       notes=note, identifier_to_api={"agency": "nyfed", "publisher_key": spec["key"]})


def definitions():
    """Yield canonical metadata after building provider-specific IDs and requests."""
    for record in _definitions():
        yield harmonize_metadata("interest_rate", record)


def _definitions():
    """Curated source definitions. XM is the common euro area, not a national rate."""
    def make(area, collection, name, request, definition, method, url, *,
             provider=None, tenor=None, construction="administered", notes=None,
             secured=None, collateral=None, day_count=None):
        index = collection == "compounded_index"
        realized = collection == "compounded_average" or index
        return dict(
            series_id=f"{area}.{request['agency']}.{collection}.{name}", collection=collection,
            geography=area, currency=CURRENCY[area], provider=provider or BANK[area],
            benchmark=name, tenor=tenor, secured=secured, collateral_type=collateral,
            rate_construction=construction, compounding="daily" if realized else None,
            looking_direction="backward" if realized else None, day_count_convention=day_count,
            frequency="daily", unit="index" if index else "percent per annum",
            definition=definition, methodology=method, source_url=url, notes=notes,
            identifier_to_api=request)

    for area, method in POLICY.items():
        yield make(area, "policy_history", "policy_rate",
                   dict(agency="bis", flow_id="WS_CBPOL", version="1.0", key="D." + area),
                   "BIS daily representative central bank policy rate across monetary regimes.", method,
                   "https://www.bis.org/pages/statistics/cbpol-doc.pdf",
                   provider="Bank for International Settlements", construction="historical_series",
                   notes="Instrument and target conventions vary with policy regime.")

    for name, code, description in [
        ("overnight_target", "V39079", "Target for overnight money market financing."),
        ("bank_rate", "V39077", "Bank Rate, the upper limit of the overnight operating band."),
        ("deposit_rate", "V39076", "Deposit rate, the lower limit of the overnight operating band."),
    ]:
        yield make("CA", "administered", name, dict(agency="boc", key=code), description,
                   "Published business-day level from the Bank of Canada operating framework.",
                   "https://www.bankofcanada.ca/valet/series/" + code, tenor="ON")

    for name, code, definition in [
        ("deposit_facility", "DFR", "Overnight deposit facility rate and current ECB steering rate."),
        ("main_refinancing", "MRR_RT", "Main refinancing operations minimum bid or fixed rate."),
        ("marginal_lending", "MLFR", "Rate on overnight central bank credit against eligible assets."),
    ]:
        key = f"D.U2.EUR.4F.KR.{code}.LEV"
        yield make("XM", "administered", name, _ecb("FM", key), definition,
                   "ECB key interest rate level on its effective date, shared by euro area members.",
                   "https://data.ecb.europa.eu/data/datasets/FM/FM." + key,
                   tenor=None if code == "MRR_RT" else "ON")

    for code, description in [
        ("DFEDTARL", "Lower bound of the federal funds target range."),
        ("DFEDTARU", "Upper bound of the federal funds target range."),
        ("IORB", "Rate paid on eligible reserve balances at Federal Reserve Banks."),
        ("RRPONTSYOFFR", "Offering rate for overnight Treasury reverse repurchase agreements."),
    ]:
        yield make("US", "administered", code, _fred(code), description,
                   "Published Federal Reserve policy setting. The two federal funds bounds are separate.",
                   "https://fred.stlouisfed.org/series/" + code, tenor="ON")
    yield make("GB", "administered", "bank_rate", dict(agency="boe", key="IUDBEDR"),
               "Official UK Bank Rate and predecessor rates.",
               "Bank of England daily policy rate history at prevailing levels.",
               "https://www.bankofengland.co.uk/boeapps/database/Bank-Rate.asp")
    yield make("JP", "administered", "call_target",
               dict(agency="bis", flow_id="WS_CBPOL", version="1.0", key="D.JP", selection="boj_call_target"),
               "BOJ guideline for the uncollateralized overnight call rate under the March 2024 framework.",
               "Select BIS Japan policy history from 21 March 2024. Restore BOJ bounds of 0 to 0.1 percent "
               "through July 2024, then use the published approximate point target.",
               "https://www.bis.org/pages/statistics/cbpol-doc.pdf",
               provider="Bank of Japan via BIS", tenor="ON", construction="regime_selection",
               notes="Initial range from https://www.boj.or.jp/en/mopo/mpmdeci/mpr_2024/k240319a.pdf")
    yield make("AU", "administered", "cash_target", dict(agency="rba", key="FIRMMCRTD"),
               "Reserve Bank of Australia target for the interbank overnight cash rate.",
               "F1 target levels. Early ranges have separate lower and upper bounds and no scalar value.",
               "https://www.rba.gov.au/statistics/cash-rate/", tenor="ON")

    indices = {
        "CORRA": (dict(agency="boc", key="CORRA.COMPOUNDED.INDEX"), "100 on 12 June 2020"),
        "SOFR": (_fred("SOFRINDEX"), "1 on 2 April 2018"),
        "SONIA": (dict(agency="boe", key="IUDZOS2"), "100 on 23 April 2018"),
        "ESTR": (_ecb("EST", "B.EU000A2QQF08.CI"), "100 on 1 October 2019"),
        "AONIA": (dict(agency="rba", key="FIRMMCTRI"), "RBA F1 total return index starting at 100 on 4 January 2011"),
    }
    for area, name, request, url, definition, construction in [
        ("CA", "CORRA", dict(agency="boc", key="AVG.INTWO"), CORRA,
         "Canadian dollar overnight general collateral repos secured by Government of Canada securities.", "trimmed_volume_weighted_median"),
        ("XM", "ESTR", _ecb("EST", "B.EU000A2X2A25.WT"), EST,
         "Euro area banks' wholesale unsecured overnight euro borrowing costs.", "trimmed_volume_weighted_mean"),
        ("US", "SOFR", _fred("SOFR"), NY, "Overnight US dollar financing secured by Treasury securities.", "volume_weighted_median"),
        ("US", "EFFR", _fred("EFFR"), NY, "Unsecured overnight federal funds transactions.", "volume_weighted_median"),
        ("GB", "SONIA", dict(agency="boe", key="IUDSOIA"), SONIA,
         "Unsecured overnight wholesale sterling borrowing by banks.", "trimmed_volume_weighted_mean"),
        ("JP", "TONA", dict(agency="boj", db="FM01", code="STRDCLUCON"),
         "https://www.stat-search.boj.or.jp/ssi/mtshtml/fm01_d_1_en.html",
         "Bank of Japan average uncollateralized overnight call rate.", "volume_weighted_mean"),
        ("AU", "AONIA", dict(agency="rba", key="FIRMMCRID"), CASH,
         "Australian unsecured interbank overnight cash rate.", "volume_weighted_mean"),
    ]:
        provider = "Federal Reserve Bank of New York" if area == "US" else BANK[area]
        collateral = {"CORRA": "Government of Canada securities", "SOFR": "US Treasuries"}.get(name)
        attrs = dict(secured=bool(collateral), collateral=collateral, provider=provider,
                     day_count="ACT/360" if area in ("US", "XM") else "ACT/365")
        yield make(area, "overnight", name, request, definition,
                   "Current calculation uses the " + construction.replace("_", " ") + " of eligible rates. Historical methodology may differ.",
                   url, tenor="ON", construction=construction, **attrs)
        if name in indices:
            selection, base = indices[name]
            yield make(area, "compounded_index", name, selection,
                       f"Cumulative value from reinvesting at {name}.",
                       f"Official daily compounded levels in original units, {base}.",
                       url, construction="published_index", **attrs)
        averages = {}
        if name == "SOFR":
            averages = {f"{n}D": _fred(f"SOFR{n}DAYAVG") for n in (30, 90, 180)}
        if name == "ESTR":
            averages = {term: _ecb("EST", f"B.EU000A2QQF{suffix}.CR")
                        for term, suffix in zip(("1W", "1M", "3M", "6M", "12M"), ("16", "24", "32", "40", "57"), strict=True)}
        for term, selection in averages.items():
            yield make(area, "compounded_average", f"{name}_{term}", selection,
                       f"Annualized realized {name} compounded over the preceding {term}.",
                       "Administrator's rolling compounded average. Day tenors count calendar days, month tenors use the administrator's calendar.",
                       url, tenor=term, construction="published_average", **attrs)


def register(db, metadata):
    """Create an independent replayable definition without overwriting curation."""
    metadata = harmonize_metadata("interest_rate", metadata)
    fields = [col[0] for col in db.execute("SELECT * FROM interest_rate_metadata LIMIT 0").description
              if not col[0].startswith("last_")]
    values = [json.dumps(metadata[k]) if k == "identifier_to_api" else metadata[k] for k in fields]
    db.execute(f"INSERT INTO interest_rate_metadata ({','.join(fields)}) "
               f"VALUES ({','.join('?' for _ in fields)}) ON CONFLICT (series_id) DO NOTHING", values)
    key = metadata["series_id"]
    if get_record(db, key)["identifier_to_api"] != metadata["identifier_to_api"]:
        raise ValueError("Conflicting interest rate request")
    return key


def get_record(db, series_id):
    cur = db.execute("SELECT * FROM interest_rate_metadata WHERE series_id=?", [series_id])
    row = cur.fetchone()
    if row is None:
        raise KeyError(series_id)
    record = dict(zip((col[0] for col in cur.description), row, strict=True))
    record["identifier_to_api"] = json.loads(record["identifier_to_api"])
    return record


def store_download(db, series_id, result):
    """Apply revisions and missing markers, preserving dates omitted by the source."""
    stamp = datetime.fromisoformat(result["downloaded_at"])
    if stamp.tzinfo is None:
        raise ValueError("Download time needs a timezone")
    rows = result["observations"]
    dates = [date.fromisoformat(row["date"]) for row in rows]
    if len(dates) != len(set(dates)):
        raise ValueError("Duplicate observation dates")
    if any(row["value"] is not None and not isfinite(row["value"]) for row in rows):
        raise ValueError("Non-finite interest rate")
    # Some rates are posted in advance. Future effective dates wait until refresh.
    current = [(day, r["value"], r.get("publication_date"), r.get("lower_bound"), r.get("upper_bound"))
               for day, r in zip(dates, rows, strict=True) if day <= stamp.date()]
    if not any(row[1] is not None or row[3] is not None for row in current):
        raise ValueError("No usable observations")
    db.begin()
    try:
        record = get_record(db, series_id)
        if result["parameters"] != record["identifier_to_api"]:
            raise ValueError("Mismatched interest rate request")
        if record["last_downloaded"] and record["last_downloaded"] > stamp:
            db.rollback()
            return record
        db.execute("""
            INSERT INTO interest_rate_observation
            SELECT ?, unnest(?::DATE[]), unnest(?::DOUBLE[]), unnest(?::DATE[]),
                   unnest(?::DOUBLE[]), unnest(?::DOUBLE[])
            ON CONFLICT (series_id,date) DO UPDATE SET value=excluded.value,
                lower_bound=excluded.lower_bound, upper_bound=excluded.upper_bound,
                publication_date=coalesce(excluded.publication_date,interest_rate_observation.publication_date)
        """, [series_id, *map(list, zip(*current))])
        db.execute("""
            UPDATE interest_rate_metadata SET last_downloaded=?, last_date=t.dt, last_value=t.val
            FROM (SELECT max(date) dt, arg_max(value,date) val FROM interest_rate_observation
                  WHERE series_id=? AND value IS NOT NULL) t WHERE series_id=?
        """, [stamp, series_id, series_id])
        db.commit()
    except Exception:
        db.rollback()
        raise
    return get_record(db, series_id)


def refresh(db, series_id, *, cache=None):
    request = get_record(db, series_id)["identifier_to_api"]
    return store_download(db, series_id, feeds.download(**request, cache=cache))
