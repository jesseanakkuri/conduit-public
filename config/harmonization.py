"""Controlled metadata vocabulary. Canonical values map to accepted aliases."""

import ast
import fcntl
from functools import lru_cache
import os
import pprint
import re
import tempfile
import unicodedata
from pathlib import Path

# Connector labels retained for the ONS raw metadata and date parser.
MONTH_MAP = dict(zip(
    "January February March April May June July August September October November December".split(),
    (f"{month:02}" for month in range(1, 13)), strict=True,
))
MONTH_MAP.update({"Q1": "01", "Q2": "04", "Q3": "07", "Q4": "10"})
FREQUENCY_MAP = {"quarters": "Quarterly", "months": "Monthly", "years": "Annual"}

# register_value updates this literal atomically. All canonical values and aliases live here.
VOCABULARY = {'concept': {'gross domestic product': ['GDP'],
             'unemployment rate': [],
             'consumer price index': ['CPI'],
             'loans to non-financial corporations': [],
             'private consumption': [],
             'exports of goods and services': [],
             'imports of goods and services': [],
             'change in inventories': [],
             'GDP deflator': [],
             'residential fixed investment': [],
             'nonresidential fixed investment': [],
             'machinery and equipment investment': [],
             'intellectual property investment': [],
             'compensation of employees': [],
             'government consumption': [],
             'gross fixed capital formation': [],
             'final domestic demand': [],
             'gross national income': [],
             'household saving rate': [],
             'household disposable income': [],
             'gross operating surplus': [],
             'core consumer price index': [],
             'producer price index': [],
             'import price index': [],
             'employment': [],
             'unemployment': [],
             'labour force': [],
             'labour force participation rate': [],
             'employment-to-population ratio': [],
             'average earnings or average wages': [],
             'job vacancies': [],
             'services consumer price index': [],
             'goods consumer price index': [],
             'food consumer price index': [],
             'residential property price index': [],
             'energy consumer price index': [],
             'export price index': [],
             'private consumption deflator': [],
             'labour cost index or unit labour cost': [],
             'industrial production index': [],
             'manufacturing production index': [],
             'mining production index': [],
             'utilities production index': [],
             'retail sales': [],
             'retail sales volume index': [],
             'real effective exchange rate': ['REER'],
             'merchandise exports': [],
             'merchandise imports': [],
             'general government net debt as a share of GDP': [],
             'bank nonperforming loans to total gross loans': [],
             'bank regulatory capital to risk-weighted assets': [],
             'bank return on assets': [],
             'bank return on equity': [],
             'broad money': [],
             'capital account balance': [],
             'contingent short-term foreign currency drains': [],
             'current account balance': [],
             'depository corporations claims on the private sector': [],
             'direct investment net incurrence of liabilities': [],
             'financial account balance': [],
             'general government expenditure': [],
             'general government gross debt at market value': [],
             'general government net lending or borrowing': [],
             'general government revenue': [],
             'official reserve assets': [],
             'official reserve assets in convertible foreign currency deposits': [],
             'official reserve assets in gold': [],
             'predetermined short-term foreign currency drains on loans securities and deposits': [],
             'total external assets': [],
             'total external liabilities': [],
             'total reserves including gold at market value': [],
             'commercial property price index': [],
             'consolidated bank international claims on an immediate counterparty basis': [],
             'credit to general government as a share of GDP': [],
             'credit to households as a share of GDP': [],
             'credit to non-financial corporations as a share of GDP': [],
             'cross-border bank claims, FX- and break-adjusted change': [],
             'cross-border bank claims, outstanding': [],
             'cross-border bank liabilities, FX- and break-adjusted change': [],
             'cross-border bank liabilities, outstanding': [],
             'debt securities outstanding, all issuers, all markets': [],
             'debt securities outstanding, all issuers, domestic market': [],
             'debt securities outstanding, all issuers, international markets': [],
             'debt securities outstanding, financial corporations, all markets': [],
             'debt securities outstanding, financial corporations, domestic market': [],
             'debt securities outstanding, financial corporations, international markets': [],
             'debt securities outstanding, general government, all markets': [],
             'debt securities outstanding, general government, domestic market': [],
             'debt securities outstanding, general government, international markets': [],
             'debt securities outstanding, non-financial corporations, all markets': [],
             'debt securities outstanding, non-financial corporations, domestic market': [],
             'debt securities outstanding, non-financial corporations, international markets': [],
             'household sector debt service ratio': [],
             'national currency units per US dollar': [],
             'nominal residential property price index': [],
             'non-financial corporations debt service ratio': [],
             'private non-financial sector credit-to-GDP gap': [],
             'private non-financial sector debt service ratio': [],
             'real residential property price index': [],
             'business confidence indicator': [],
             'composite leading indicator': [],
             'consumer confidence indicator': [],
             'consumer confidence survey balance': [],
             'consumer expectations for the economy': [],
             'domestic value added in foreign gross exports as a share of total gross exports': [],
             'employment in agriculture forestry and fishing': [],
             'employment in construction': [],
             'employment in financial and insurance activities': [],
             'employment in information and communication': [],
             'employment in manufacturing': [],
             'employment in mining and quarrying': [],
             'employment in wholesale and retail trade': [],
             'employment-based unit labour cost index': [],
             'foreign value added share of gross exports': [],
             'house price-to-income ratio index': [],
             'house price-to-rent ratio index': [],
             'manufacturing business confidence survey balance': [],
             'manufacturing production expectations': [],
             'nominal house price index': [],
             'real GDP per hour worked': [],
             'real GDP per person employed index': [],
             'real gross value added in agriculture forestry and fishing': [],
             'real gross value added in construction': [],
             'real gross value added in financial and insurance activities': [],
             'real gross value added in information and communication': [],
             'real gross value added in manufacturing': [],
             'real gross value added in mining and quarrying': [],
             'real gross value added in wholesale and retail trade': [],
             'real house price index': [],
             'residential rent price index': []},
 'geography': {'Hong Kong': ['HK', 'HKG', 'Hong Kong SAR'],
               'Singapore': ['SG', 'SGP'],
               'New Zealand': ['NZ', 'NZL'],
               'United Kingdom': ['UK', 'U.K.', 'GB', 'GBR'],
               'United States': ['US', 'U.S.', 'USA', 'United States of America'],
               'Australia': ['AU', 'AUS'],
               'Canada': ['CA', 'CAN'],
               'Japan': ['JP', 'JPN'],
               'Germany': ['DE', 'DEU'],
               'Spain': ['ES', 'ESP'],
               'France': ['FR', 'FRA'],
               'Italy': ['IT', 'ITA'],
               'Netherlands': ['NL', 'NLD'],
               'Switzerland': ['CH', 'CHE'],
               'Sweden': ['SE', 'SWE'],
               'Norway': ['NO', 'NOR'],
               'Denmark': ['DK', 'DNK'],
               'Finland': ['FI', 'FIN'],
               'Belgium': ['BE', 'BEL'],
               'Austria': ['AT', 'AUT'],
               'Portugal': ['PT', 'PRT'],
               'Ireland': ['IE', 'IRL'],
               'Euro area': ['U2', 'XM', 'Eurozone']},
 'provider': {'censtatd': ['Census and Statistics Department of Hong Kong'],
              'singstat': ['Singapore Department of Statistics', 'SingStat'],
              'stats_nz': ['Stats NZ'],
              'cbs_nl': ['Statistics Netherlands', 'CBS Netherlands'],
              'abs': ['Australian Bureau of Statistics'],
              'ons': ['Office for National Statistics'],
              'statcan': ['StatsCan', 'Statistics Canada'],
              'estat': ['e-Stat'],
              'japan_cabinet': ['Cabinet Office of Japan'],
              'census': ['US Census Bureau'],
              'world_bank': ['World Bank'],
              'bea': ['Bureau of Economic Analysis'],
              'bls': ['Bureau of Labor Statistics'],
              'fred': ['Federal Reserve Economic Data', 'Federal Reserve H.15 / FRED'],
              'destatis': ['Federal Statistical Office of Germany'],
              'ine_es': ['National Statistics Institute of Spain'],
              'insee_fr': ['National Institute of Statistics and Economic Studies of France',
                           'INSEE'],
              'istat_it': ['Italian National Institute of Statistics', 'Istat'],
              'swiss_fso': ['Swiss Federal Statistical Office', 'Swiss FSO'],
              'seco': ['State Secretariat for Economic Affairs', 'SECO Switzerland'],
              'scb': ['Statistics Sweden'],
              'ssb': ['Statistics Norway'],
              'statbank_dk': ['Statistics Denmark', 'StatBank Denmark'],
              'statfin': ['Statistics Finland'],
              'eurostat': [],
              'eurostat_derived': [],
              'derived_accounts': [],
              'statbel_be': ['Statbel'],
              'nbb_be': ['National Bank of Belgium', 'NBB'],
              'cso_ie': ['Central Statistics Office Ireland'],
              'statistik_at': ['Statistics Austria', 'Statistik Austria'],
              'ine_pt': ['Statistics Portugal'],
              'ecb': ['European Central Bank'],
              'bis': ['Bank for International Settlements'],
              'oecd': ['Organisation for Economic Co-operation and Development'],
              'imf': ['International Monetary Fund'],
              'boc': ['Bank of Canada', 'boc_zero'],
              'bundesbank': ['Deutsche Bundesbank'],
              'bdf': ['Banque de France / Euronext', 'Banque de France'],
              'boe': ['Bank of England'],
              'mof': ['Japan Ministry of Finance', 'mof_bills'],
              'dmo': ['UK Debt Management Office'],
              'rba': ['Reserve Bank of Australia'],
              'aft': ['Agence France Trésor'],
              'fed': ['Federal Reserve'],
              'nyfed': ['Federal Reserve Bank of New York'],
              'boj': ['Bank of Japan', 'Bank of Japan via BIS']},
 'frequency': {'daily': ['day'],
               'weekly': ['week'],
               'monthly': ['month'],
               'quarterly': ['quarter'],
               'annual': ['year', 'calendar year', 'yearly'],
               'fiscal_year': ['fiscal year'],
               'semiannual': [],
               'auction': ['per auction']},
 'seasonal_adjustment': {'seasonally_adjusted': ['SA',
                                                 'seasonally adjusted series',
                                                 'seasonally adjusted annual rate',
                                                 'seasonally adjusted at annual rates'],
                         'not_seasonally_adjusted': ['NSA', 'unadjusted', 'original series']},
 'unit': {'NZD': ['New Zealand dollar', 'New Zealand dollars'],
          'GBP': ['£', 'British pound', 'pounds sterling'],
          'CAD': ['Canadian dollar', 'Canadian dollars'],
          'JPY': ['yen', 'Japanese yen'],
          'USD': ['US dollar', 'US dollars'],
          'percent': ['%', 'percentage'],
          'AUD': ['Australian dollar', 'Australian dollars'],
          'EUR': ['euro', 'euros'],
          'CHF': ['Swiss franc', 'Swiss francs'],
          'SEK': ['Swedish krona', 'Swedish kronor'],
          'NOK': ['Norwegian krone', 'Norwegian kroner'],
          'number': [],
          'DKK': ['Danish krone', 'Danish kroner'],
          'proportion': ['fraction'],
          'index': [],
          'SGD': ['Singapore dollar', 'Singapore dollars'],
          'HKD': ['Hong Kong dollar', 'Hong Kong dollars'],
          'USD per hour': [],
          'DKK per hour': [],
          'domestic currency': [],
          'domestic currency per USD': [],
          'percentage points': [],
          'PPP-adjusted USD per hour': [],
          'percentage balance': [],
          'percent per annum': ['% p.a.', 'percent per year', 'annual percent']},
 'scalar_unit': {1: ['unit', 'units'],
                 100: ['hundred', 'hundreds'],
                 1000: ['thousand', 'thousands'],
                 1000000: ['million', 'millions'],
                 1000000000: ['billion', 'billions'],
                 1000000000000: ['trillion', 'trillions'],
                 10000: []},
 'price_basis': {'real': [], 'nominal': [], 'not_applicable': ['N/A']},
 'stock_flow': {'stock': [], 'flow': [], 'not_applicable': ['N/A']},
 'measure_type': {'level': [], 'index': [], 'rate': [], 'percent_change': ['percentage change']},
 'annualization': {'annual_rate': ['annualized',
                                   'annualised',
                                   'SAAR',
                                   'seasonally adjusted annual rate',
                                   'seasonally adjusted at annual rates'],
                   'not_annualized': ['not annualised', 'non-annualized'],
                   'not_applicable': []},
 'reference_period': {'2017': [],
                      '2020': [],
                      '2024': [],
                      '2024-25': [],
                      '2025': [],
                      '2015': [],
                      '2021': [],
                      'not_applicable': [],
                      '2019-10 to 2020-09': [],
                      '1982-1984=100': [],
                      '2010': [],
                      '2022': [],
                      '1999': [],
                      '2006': [],
                      '2011': [],
                      '2014': []},
 'currency': {'NZD': ['New Zealand dollar', 'New Zealand dollars'],
              'GBP': ['£', 'British pound', 'pounds sterling'],
              'CAD': ['Canadian dollar', 'Canadian dollars'],
              'JPY': ['yen', 'Japanese yen'],
              'USD': ['US dollar', 'US dollars'],
              'AUD': ['Australian dollar', 'Australian dollars'],
              'EUR': ['euro', 'euros'],
              'CHF': ['Swiss franc', 'Swiss francs'],
              'SEK': ['Swedish krona', 'Swedish kronor'],
              'NOK': ['Norwegian krone', 'Norwegian kroner'],
              'DKK': ['Danish krone', 'Danish kroner'],
              'SGD': ['Singapore dollar', 'Singapore dollars'],
              'HKD': ['Hong Kong dollar', 'Hong Kong dollars'],
              'DEM': ['Deutsche Mark'],
              'FRF': ['French franc']},
 'tenor': {'ON': ['overnight', 'O/N'],
           '30D': ['30 day', '30 days'],
           '90D': ['90 day', '90 days'],
           '180D': ['180 day', '180 days'],
           '1W': ['1 week', '1 weeks'],
           '4W': ['4 week', '4 weeks'],
           '1M': ['1 month', '1 months'],
           '3M': ['3 month', '3 months'],
           '6M': ['6 month', '6 months'],
           '12M': ['12 month', '12 months'],
           '1Y': ['1 year', '1 years'],
           '2Y': ['2 year', '2 years'],
           '3Y': ['3 year', '3 years'],
           '5Y': ['5 year', '5 years'],
           '7Y': ['7 year', '7 years'],
           '10Y': ['10 year', '10 years'],
           '15Y': ['15 year', '15 years'],
           '20Y': ['20 year', '20 years'],
           '25Y': ['25 year', '25 years'],
           '30Y': ['30 year', '30 years'],
           '35Y': ['35 year', '35 years'],
           '40Y': ['40 year', '40 years']},
 'compounding': {'continuous': ['continuously compounded'],
                 'semiannual': ['semi-annual'],
                 'daily': []},
 'instrument': {'treasury_bill': ['T-bill'], 'government_bond': []},
 'yield_type': {'yield_to_maturity': ['YTM'],
                'par': [],
                'benchmark_ytm': [],
                'discount_rate': [],
                'bill_yield': [],
                'zero_coupon_spot': []},
 'maturity_convention': {'representative_term': [],
                         'constant_maturity': [],
                         'issue_term': [],
                         'benchmark': []},
 'market': {'primary': [], 'secondary': []},
 'construction': {'auction_average': [],
                  'mid_market': [],
                  'interpolated': [],
                  'yield_at_average_price': [],
                  'weighted_average': [],
                  'observed': [],
                  'fitted': []},
 'quotation_basis': {'investment': [], 'bank_discount': [], 'yield': []},
 'inflation_adjustment': {'nominal': []},
 'rate_construction': {'administered': [],
                       'published_index': [],
                       'published_average': [],
                       'historical_series': [],
                       'regime_selection': [],
                       'trimmed_volume_weighted_mean': [],
                       'trimmed_volume_weighted_median': [],
                       'volume_weighted_mean': [],
                       'volume_weighted_median': []},
 'bond_collection': {'curve': [], 'bill_secondary': [], 'bill_auction': []},
 'rate_collection': {'overnight': [],
                     'policy_history': [],
                     'compounded_index': [],
                     'compounded_average': [],
                     'administered': []},
 'issuer': {'central government': [], 'AAA euro area central governments': []},
 'collateral_type': {'US Treasuries': ['U.S. Treasuries'], 'Government of Canada securities': []},
 'day_count_convention': {'ACT/365': ['Actual/365'], 'ACT/360': ['Actual/360']},
 'looking_direction': {'backward': ['backward looking']}}


def _key(value):
    if type(value) not in (str, int):
        raise ValueError("Use a text label or integer vocabulary value")
    text = unicodedata.normalize("NFKC", str(value)).casefold().strip()
    if not text:
        raise ValueError("Empty vocabulary value")
    return re.sub(r"[\s_-]+", " ", text)


def _vocabulary_node(source):
    return next(n for n in ast.parse(source).body if isinstance(n, ast.Assign)
                and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "VOCABULARY")


def _source():
    path = Path(__file__).resolve()
    source = path.read_text(encoding="utf-8")
    node = _vocabulary_node(source)
    return path, source.splitlines(keepends=True), node, ast.literal_eval(node.value)


def list_values(field):
    """Return current canonical values and aliases, including registrations in this session."""
    return _source()[3][field]


def _resolve(entries, value):
    key = _key(value)
    return next((name for name, aliases in entries.items()
                 if any(_key(label) == key for label in (name, *aliases))), None)


@lru_cache(maxsize=1)
def _index(source):
    # Index one exact source revision so register_value changes are visible immediately.
    node = _vocabulary_node(source)
    index = {}
    for field, entries in ast.literal_eval(node.value).items():
        lookup = index[field] = {}
        for canonical, aliases in entries.items():
            for label in (canonical, *aliases):
                if lookup.setdefault(_key(label), canonical) != canonical:
                    raise ValueError(f"Ambiguous {field} label {label!r}")
    return index


def resolve_fields(fields):
    return _resolve_columns(fields, {field: field for field in fields})


def _resolve_columns(fields, columns):
    """Resolve by column so geography and proxy_for can use the same vocabulary."""
    vocabulary = _index(Path(__file__).read_text(encoding="utf-8"))
    resolved = {}
    for column, field in columns.items():
        value = fields[column]
        entries = vocabulary[field]
        if value is None:
            resolved[column] = None
            continue
        canonical = entries.get(_key(value))
        if canonical is None:
            raise ValueError(f"Unregistered {field} value {value!r}. Inspect list_values({field!r}), "
                             "then register the value or add it as an alias.")
        resolved[column] = canonical
    return resolved


def register_value(field, value, *, aliases=()):
    """Persist a new canonical value or attach aliases to an existing one."""
    if isinstance(aliases, str):
        raise ValueError("Pass aliases as a sequence of labels")
    # Lock the directory because atomic replacement changes the file's inode.
    lock = os.open(Path(__file__).resolve().parent, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path, lines, node, vocabulary = _source()
        entries = vocabulary[field]
        canonical = _resolve(entries, value)
        if canonical is None:
            canonical = str(value).strip()
            if field == "scalar_unit":
                if not canonical.isdecimal() or not 0 < int(canonical) < 2**63:
                    raise ValueError("A scalar multiplier must be a positive BIGINT")
                canonical = int(canonical)
            entries[canonical] = []
        for alias in aliases:
            owner = _resolve(entries, alias)
            if owner is not None and owner != canonical:
                raise ValueError(f"Alias {alias!r} already belongs to {owner!r}")
            if owner is None:
                entries[canonical].append(alias)
        if vocabulary == ast.literal_eval(node.value):
            return canonical
        lines[node.lineno-1:node.end_lineno] = [
            "VOCABULARY = " + pprint.pformat(vocabulary, width=100, sort_dicts=False) + "\n"
        ]
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temp:
            try:
                temp.writelines(lines)
                temp.flush()
                os.fchmod(temp.fileno(), path.stat().st_mode & 0o777)
                os.replace(temp.name, path)
            finally:
                Path(temp.name).unlink(missing_ok=True)
        return canonical
    finally:
        os.close(lock)


# Map physical columns to vocabulary names. The catalog schemas remain independent.
def _fields(names):
    return {name: name for name in names.split()}


_SHARED = _fields("provider geography frequency unit")
_FINANCIAL = {**_SHARED, **_fields("currency tenor compounding")}
CATALOG_FIELDS = {
    "series": {
        **_SHARED,
        **_fields("concept seasonal_adjustment scalar_unit price_basis stock_flow "
                  "measure_type annualization reference_period"),
    },
    "bond": {
        **_FINANCIAL, "proxy_for": "geography", "collection": "bond_collection",
        **_fields("issuer instrument yield_type maturity_convention market construction "
                  "quotation_basis inflation_adjustment"),
    },
    "interest_rate": {
        **_FINANCIAL, "collection": "rate_collection",
        **_fields("collateral_type rate_construction looking_direction day_count_convention"),
    },
}


def harmonize_metadata(catalog, metadata):
    """Return a copy with canonical descriptors, leaving IDs and replay requests intact."""
    return {**metadata, **_resolve_columns(metadata, CATALOG_FIELDS[catalog])}
