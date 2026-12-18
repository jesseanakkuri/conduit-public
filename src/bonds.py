"""Bond registry. Each definition is independently replayable with its saved request."""
import json
from datetime import datetime
from math import isfinite

from config.harmonization import harmonize_metadata
from src.connection import bonds as feeds

SCHEMA = """
CREATE TABLE IF NOT EXISTS bond_metadata (
    series_id VARCHAR PRIMARY KEY, collection VARCHAR NOT NULL,
    provider VARCHAR NOT NULL, geography VARCHAR NOT NULL, currency VARCHAR NOT NULL,
    issuer VARCHAR NOT NULL, instrument VARCHAR NOT NULL, tenor VARCHAR NOT NULL,
    yield_type VARCHAR NOT NULL, maturity_convention VARCHAR NOT NULL,
    market VARCHAR NOT NULL, construction VARCHAR NOT NULL, compounding VARCHAR,
    quotation_basis VARCHAR, inflation_adjustment VARCHAR NOT NULL,
    unit VARCHAR NOT NULL, frequency VARCHAR NOT NULL,
    definition VARCHAR NOT NULL, methodology VARCHAR NOT NULL, source_url VARCHAR NOT NULL,
    proxy_for VARCHAR, notes VARCHAR, identifier_to_api JSON NOT NULL,
    last_downloaded TIMESTAMPTZ, last_date DATE, last_value DOUBLE
);
CREATE TABLE IF NOT EXISTS bond_observation (
    series_id VARCHAR REFERENCES bond_metadata(series_id), date DATE,
    value DOUBLE CHECK (isfinite(value)), source_url VARCHAR,
    PRIMARY KEY (series_id, date)
);
"""

YEARS = ("1Y", "2Y", "3Y", "5Y", "7Y", "10Y")
LONG = ("15Y", "20Y", "25Y", "30Y")
SHORT = ("3M", "6M")
BILLS = ("1M", *SHORT, "1Y")
CURRENCIES = dict(CA="CAD", DE="EUR", FR="EUR", US="USD", JP="JPY", GB="GBP", AU="AUD", U2="EUR")
H15 = "https://www.federalreserve.gov/releases/h15/"


def direct_definitions():
    """Federal Reserve counterparts for the US selections, with distinct IDs."""
    from src.connection.us_direct import ROUTES, URLS
    for record in definitions():
        spec = ROUTES.get(record["series_id"])
        if spec and spec["agency"] == "fed":
            yield dict(record, series_id=record["series_id"].replace(".fred.", ".fed."),
                       provider="fed", source_url=URLS[spec["feed"]],
                       identifier_to_api={"agency": "fed", "key": spec["key"]})


def definitions():
    """Yield canonical metadata after building provider-specific IDs and requests."""
    for record in _definitions():
        yield harmonize_metadata("bond", record)


def _definitions():
    """Yield curated selections. Source definitions and methods are paraphrased."""
    def make(country, tenor, request, provider, url, definition, method, *,
             kind="zero_coupon_spot", construction="fitted", compounding=None,
             basis="yield", collection="curve", notes=None, proxy=None):
        auction = collection == "bill_auction"
        bill = collection.startswith("bill_")
        if bill:
            convention = "issue_term" if auction else "representative_term"
        else:
            convention = "benchmark" if kind == "benchmark_ytm" else "constant_maturity"
        return dict(
            series_id=f"{country}.{request['agency']}.{collection}.{tenor}",
            collection=collection, geography=country, currency=CURRENCIES[country],
            provider=provider, issuer="AAA euro area central governments" if proxy else "central government",
            instrument="treasury_bill" if bill else "government_bond", tenor=tenor,
            yield_type=kind, maturity_convention=convention, market="primary" if auction else "secondary",
            construction=construction, compounding=compounding, quotation_basis=basis,
            inflation_adjustment="nominal", unit="percent per annum", frequency="auction" if auction else "daily",
            definition=definition, methodology=method, source_url=url, notes=notes,
            proxy_for=proxy, identifier_to_api=request)

    for t in (*SHORT, *YEARS, *LONG):
        n = int(t[:-1]) * 100 // (12 if t.endswith("M") else 1)
        yield make("CA", t, dict(agency="boc_zero", key=f"ZC{n:03}YR"), "Bank of Canada",
                   feeds.BOC + "rates/interest-rates/bond-yield-curves/",
                   "Implied rate on a single Canadian government payment at maturity.",
                   "Fitted to Government of Canada bonds and bills in quarter-year steps. Multiply source decimals by 100.",
                   compounding="continuous", notes="Typically published weekly with a two-week lag. Bolder et al. (2004), doi:10.34989/swp-2004-48.")
        if t in LONG:
            continue  # RBA F17 ends at 10 years.
        yield make("AU", t, dict(agency="rba", key=f"FZCY{n}D"), "Reserve Bank of Australia",
                   feeds.RBA, "F17 analytical zero-coupon yield on Australian government debt.",
                   "Estimated from the government securities curve at quarterly maturity intervals without removing term premia.",
                   compounding="continuous", notes="Historical Yields sheet through 2016, then F17 yields CSV.")
    for t in (*YEARS, *LONG):
        y = int(t[:-1])
        yield make("DE", t, dict(agency="bundesbank", key=f"D.I.ZST.ZI.EUR.S1311.B.A604.R{y:02}XX.R.A.A._Z._Z.A"),
                   "Deutsche Bundesbank",
                   "https://www.bundesbank.de/en/statistics/money-and-capital-markets/interest-rates-and-yields/daily-term-structure-on-listed-federal-securities-651570",
                   "German Federal security spot rate at fixed residual maturity.",
                   "Svensson term structure estimated from listed Federal securities, daily ZST series.")
        yield make("FR", t, dict(agency="bdf", key=f"FM.D.FR.EUR.FR2.BB.FRMOYTEC{y}.HSTA"),
                   "Banque de France / Euronext",
                   "https://www.banque-france.fr/fr/statistiques/taux-et-cours/indices-obligataires-2026-09-15",
                   f"CNO-TEC{y} actuarial yield of a hypothetical French Treasury security with {y} years remaining.",
                   "Interpolate surrounding Treasury security yields to a constant remaining life. Webstat reports end-of-period percentages.",
                   kind="yield_to_maturity", construction="interpolated")
    for t in (*YEARS, *LONG, "40Y"):
        yield make("JP", t, dict(agency="mof", key=t), "Japan Ministry of Finance",
                   feeds.MOF + "reference/interest_rate/qa.htm",
                   "Japanese government bond compound yield for a fixed remaining maturity.",
                   "Read from the curve based on prevailing secondary prices for fixed-rate JGBs.",
                   kind="yield_to_maturity", construction="interpolated", compounding="semiannual")
    for t in SHORT:
        key = "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_" + t
        yield make("U2", t, dict(agency="ecb", flow_id="YC", version="1.0", key=key),
                   "European Central Bank", "https://data.ecb.europa.eu/data/datasets/YC/YC." + key,
                   "AAA-rated euro area central government zero-coupon spot rate.",
                   "ECB Svensson fit with continuous compounding and yield error minimisation.",
                   compounding="continuous", proxy="DE",
                   notes="German short-end proxy only. Pool includes Germany and other AAA sovereigns. "
                         "Spread to German Bubills varies. No fixed basis-point tracking bound assumed.")
    for t in ("6M", *YEARS, *LONG, "35Y", "40Y"):
        yield make("GB", t, dict(agency="boe", key=str(0.5 if t == "6M" else float(t[:-1]))),
                   "Bank of England", "https://www.bankofengland.co.uk/statistics/yield-curves",
                   "Nominal UK government liability spot yield for one payment at maturity.",
                   "Fitted gilt curve, daily nominal spot sheet, maturity in years. Availability depends on reliably priced instruments.",
                   compounding="continuous", notes="Short maturities can be missing.")
    for t in ("1M", *SHORT, *YEARS, "20Y", "30Y"):
        yield make("US", t, dict(agency="fred", series_id="DGS" + t.replace("Y", "").replace("M", "MO")),
                   "Federal Reserve H.15 / FRED", H15,
                   "Nominal Treasury constant-maturity yield on an investment basis.",
                   "US Treasury reads fixed maturities from its par curve estimated from indicative secondary market bid quotations.",
                   kind="par", basis="investment", notes="https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=yield")
    for t in YEARS[1:]:
        yield make("CA", t, dict(agency="boc", key=f"BD.CDN.{t}R.DQ.YLD"),
                   "Bank of Canada", feeds.BOC + "rates/interest-rates/canadian-bonds/",
                   "Yield to maturity on the selected Canadian government benchmark issue.",
                   "Representative traded security rolls as the market adopts a new benchmark. Remaining maturity drifts.",
                   kind="benchmark_ytm", construction="observed")
    for t, us, ca, auction in zip(BILLS, ("DTB4WK", "DTB3", "DTB6", "DTB1YR"),
                                  ("30D", "90D", "180D", "1Y"), ("V1592248173", "V80691303", "V80691304", "V80691305"), strict=True):
        yield make("US", "4W" if t == "1M" else t, dict(agency="fred", series_id=us),
                   "Federal Reserve H.15 / FRED", H15, "US Treasury bill secondary-market discount rate.",
                   "Bank discount quotation on face value using a 360-day year.",
                   collection="bill_secondary", construction="observed", kind="discount_rate", basis="bank_discount")
        url = feeds.BOC + "rates/interest-rates/t-bill-yields/"
        yield make("CA", t, dict(agency="boc", key=f"TB.CDN.{ca}.MID"), "Bank of Canada", url,
                   "Secondary-market Government of Canada Treasury bill yield.",
                   "Bank of Canada Valet daily mid-market yield for the specified bill term.",
                   collection="bill_secondary", construction="mid_market", kind="bill_yield")
        yield make("CA", t, dict(agency="boc", key=auction), "Bank of Canada", url,
                   "Canadian Treasury bill average auction yield.",
                   "Bank of Canada published average yield for the bill auction. Preserve reported dates.",
                   collection="bill_auction", construction="auction_average", kind="bill_yield",
                   notes="Temporary issuance May 2024 to July 2025." if t == "1M" else None)
    for t in (*SHORT, "1Y"):
        yield make("JP", t, dict(agency="mof_bills", key=t[:-1] + ("-month" if t.endswith("M") else "-year")),
                   "Japan Ministry of Finance", feeds.MOF + "auction/past_auction_results/index.html",
                   "Treasury Discount Bill yield at the average accepted price.",
                   "Use the MOF yield at average price in percent by auction date and original issue category.",
                   collection="bill_auction", construction="yield_at_average_price", kind="bill_yield")


    for months in (1, 3, 6):
        yield make("GB", f"{months}M", dict(agency="dmo", months=months), "UK Debt Management Office",
                   "https://www.dmo.gov.uk/data/treasury-bills/tender-results/",
                   "Average yield for a weekly UK Treasury bill tender.",
                   "DMO report D2.2A average yield by original bill term, dated by week ending.",
                   collection="bill_auction", construction="auction_average", kind="bill_yield",
                   notes="Partial history. Latest Friday report or supply extracted DMO weekly reports.")
    for months in (3, 6, 12):
        yield make("FR", "1Y" if months == 12 else f"{months}M", dict(agency="aft", months=months),
                   "Agence France Trésor", "https://www.aft.gouv.fr/en/dernieres-adjudications",
                   "Weighted average accepted rate for a French BTF auction.",
                   "Use the published BTF term category and auction date. Conduit selects the issue closest "
                   "to 13, 26 or 52 weeks within category when several are sold, rejecting ties.",
                   collection="bill_auction", construction="weighted_average", kind="bill_yield",
                   notes="Partial history. Latest auction page or supply extracted AFT issuance reports.")


def register(db, metadata):
    metadata = harmonize_metadata("bond", metadata)
    fields = [c[0] for c in db.execute("SELECT * FROM bond_metadata LIMIT 0").description
              if not c[0].startswith("last_")]
    values = [json.dumps(metadata[k]) if k == "identifier_to_api" else metadata[k] for k in fields]
    db.execute(f"INSERT INTO bond_metadata ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)}) "
               "ON CONFLICT (series_id) DO NOTHING", values)
    if get_record(db, metadata["series_id"])["identifier_to_api"] != metadata["identifier_to_api"]:
        raise ValueError("Conflicting bond identity")
    return metadata["series_id"]


def get_record(db, series_id):
    cur = db.execute("SELECT * FROM bond_metadata WHERE series_id=?", [series_id])
    row = cur.fetchone()
    if row is None:
        raise KeyError(series_id)
    record = dict(zip((c[0] for c in cur.description), row, strict=True))
    record["identifier_to_api"] = json.loads(record["identifier_to_api"])
    return record


def store_download(db, series_id, result):
    record = get_record(db, series_id)
    if result["parameters"] != record["identifier_to_api"]:
        raise ValueError("Mismatched bond request")
    rows = result["observations"]
    dates = [r["date"] for r in rows]
    values = [r["value"] for r in rows]
    if len(set(dates)) != len(dates) or not any(v is not None for v in values):
        raise ValueError("Duplicate dates or no usable yields")
    if any(v is not None and not isfinite(v) for v in values):
        raise ValueError("Non-finite yield")
    stamp = datetime.fromisoformat(result["downloaded_at"])
    if record["last_downloaded"] and stamp < record["last_downloaded"]:
        return record
    db.begin()
    try:
        db.execute("""
            INSERT INTO bond_observation
            SELECT ?, unnest(?::VARCHAR[])::DATE, unnest(?::DOUBLE[]), unnest(?::VARCHAR[])
            ON CONFLICT (series_id,date) DO UPDATE SET value=excluded.value, source_url=excluded.source_url
        """, [series_id, dates, values, [r.get("source_url") for r in rows]])
        db.execute("""
            UPDATE bond_metadata SET last_downloaded=?, last_date=t.date, last_value=t.value
            FROM (SELECT date,value FROM bond_observation WHERE series_id=? AND value IS NOT NULL
                  ORDER BY date DESC LIMIT 1) t WHERE series_id=?
        """, [stamp, series_id, series_id])
        db.commit()
    except Exception:
        db.rollback()
        raise
    return get_record(db, series_id)


def refresh(db, series_id, *, cache=None, reports=None):
    request = get_record(db, series_id)["identifier_to_api"]
    return store_download(db, series_id, feeds.download(**request, cache=cache, reports=reports))
