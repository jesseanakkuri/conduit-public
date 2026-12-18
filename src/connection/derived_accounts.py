"""Reproducible local estimates from national accounts component series."""
import csv
import io
from datetime import date
from math import isfinite

from . import censtatd_hk, eurostat, japan_cabinet, pxweb, singstat_sg, stats_nz_headline as nz, uk_ons, us_fred
from .eurostat_volume import METHOD, chain

FDD = 'final domestic demand'
NRI = 'nonresidential fixed investment'
GOS = 'gross operating surplus'
RATE = 'household saving rate'
COUNTRIES = {
    'NO': ('Norway', 'NOK'), 'IE': ('Ireland', 'EUR'), 'BE': ('Belgium', 'EUR'),
    'SG': ('Singapore', 'SGD'), 'HK': ('Hong Kong', 'HKD'), 'JP': ('Japan', 'JPY'),
    'NZ': ('New Zealand', 'NZD'), 'GB': ('United Kingdom', 'GBP'), 'US': ('United States', 'USD'),
}
RECIPES = {**{g + '_demand': FDD for g in ('NO', 'SG', 'HK', 'JP', 'NZ', 'GB')},
           **{g + '_investment': NRI for g in ('NO', 'SG', 'BE', 'IE')},
           'US_surplus': GOS, 'NO_surplus': GOS, 'NZ_rate': RATE}


def describe(recipe):
    concept = RECIPES[recipe]
    geo = recipe[:2]
    country, currency = COUNTRIES[geo]
    rate = concept == RATE
    real = concept in (FDD, NRI)
    return dict(name_from_provider=f'Local estimate: {country} {concept}', geography=country,
                concept=concept, frequency='annual' if geo == 'BE' else 'quarterly',
                price_basis='real' if real else 'not_applicable' if rate else 'nominal',
                reference_period='2020' if real else None,
                unit='percent' if rate else currency,
                scalar_unit=1 if rate else 10**9 if geo in ('US', 'JP') else 10**6,
                measure_type='rate' if rate else 'level',
                stock_flow='not_applicable' if rate else 'flow',
                annualization='not_applicable' if rate else 'annual_rate' if geo in ('US','JP') else 'not_annualized',
                seasonal_adjustment='seasonally_adjusted' if geo in ('US','JP','GB','NZ') else 'not_seasonally_adjusted')


def clean(rows):
    result = {}
    for day, value in rows:
        if value in (None, '', '.', 'NA'):
            continue
        key = str(day)[:10]
        date.fromisoformat(key)
        if key in result or not isfinite(float(value)):
            raise ValueError('Invalid component observation at ' + key)
        result[key] = float(value)
    if not result:
        raise ValueError('No usable component observations')
    return result


def volumes(pairs, signs):
    """Revalue each component at its prior-year implicit price before adding."""
    if len(pairs) != len(signs):
        raise ValueError('Missing component weight')
    dates = sorted(set.intersection(*(set(s) for pair in pairs for s in pair)))
    current, previous = {}, {}
    for year in sorted({int(d[:4]) for d in dates}):
        prior = [d for d in dates if int(d[:4]) == year - 1]
        if len(prior) != 4:
            continue
        weights = [sign * sum(cp[d] for d in prior) / sum(vol[d] for d in prior)
                   for (cp, vol), sign in zip(pairs, signs)]
        for d in dates:
            if int(d[:4]) == year:
                current[d] = sum(sign * cp[d] for (cp, _), sign in zip(pairs, signs))
                previous[d] = sum(w * vol[d] for (_, vol), w in zip(pairs, weights))
    if not previous or min(previous.values()) <= 0 or min(current.values()) <= 0:
        raise ValueError('Invalid aggregate or insufficient overlap')
    return chain(current, previous)


def nz_inputs(rate):
    spec = nz.HEADLINES['household_disposable_income' if rate else 'private_consumption_real']
    url = nz._release_url(spec)
    refs = (['B08N000S500', 'B06NR00S500', 'D080000S500'] if rate else
            [p + code for code in ('30P30G', '30P30C', '01P51T4') for p in ('NSC', 'RSC')])
    rows = {('SNEQ.SG04S' if rate else 'SNEQ.SG02') + r: [] for r in refs}
    for r in csv.DictReader(io.StringIO(nz._get(url).content.decode('utf-8-sig'))):
        key = r['Series_reference']
        if key in rows:
            if r['Magnitude' if rate else 'MAGNITUDE'] != '6':
                raise ValueError('Stats NZ magnitude changed')
            rows[key].append((nz._period(r['period' if rate else 'Period']), r['value' if rate else 'Data_value']))
    return {url + '#' + k: clean(v) for k, v in rows.items()}


def inputs(recipe):
    geo, concept = recipe[:2], RECIPES[recipe]
    out = {}
    if geo == 'NZ':
        return nz_inputs(concept == RATE)
    if geo == 'US':
        for code in ('W326RC1Q027SBEA', 'B456RC1Q027SBEA'):
            m = us_fred.get_series_metadata(code)
            if (m['units'], m['seasonal_adjustment']) != ('Billions of Dollars', 'Seasonally Adjusted Annual Rate'):
                raise ValueError('FRED units or adjustment changed')
            out[code] = clean((r['date'], r['value']) for r in us_fred.get_timeseries(code)['observations'])
    elif concept == GOS:
        for code in ('I3091_', 'U37000'):
            dims = dict(Transaksjoner=code, Sektor='h110000', ContentsCode='LPriser')
            out['SSB 11020 h110000 LPriser ' + code] = clean(pxweb.get_timeseries('NO', '11020', dims))
    elif geo in ('NO', 'IE', 'BE'):
        for item in ('P51G', 'N111G' if concept == NRI else 'P3'):
            for unit in ('CP_MNAC', 'PYP_MNAC' if geo == 'BE' else 'CLV20_MNAC'):
                ds = ('nama' if geo == 'BE' else 'namq') + ('_10_an6' if item == 'N111G' else '_10_gdp')
                dims = dict(geo=geo, unit=unit, freq='A' if geo == 'BE' else 'Q')
                if geo != 'BE':
                    dims['s_adj'] = 'NSA'
                dims['asset10' if item == 'N111G' else 'na_item'] = item
                out[eurostat.identifier(ds, dims)] = clean(eurostat.get_timeseries(ds, dims))
    elif geo == 'SG':
        tables, codes = (('M014871 M014811', ('1.1', '1.2.1')) if concept == FDD else
                         ('M014891 M014841', ('1', '1.1.1')))
        for code in codes:
            for table in tables.split():
                out[table + ':' + code] = clean(singstat_sg.get_series(table, code)[2])
    elif geo == 'GB':
        for code in 'abjq abjr haye hayo nmrp nmry npqs npqt'.split():
            section = 'nationalaccounts/satelliteaccounts' if code.startswith('ab') else 'grossdomesticproductgdp'
            uri = f'/economy/{section}/timeseries/{code}/qna'
            data = uk_ons.get_timeseries_data(uri)
            out[uri] = clean(zip(data['date'], data['value'], strict=True))
    elif geo == 'HK':
        for code in ('PCE', 'GCE', 'GDFCF'):
            for table, sv in [('310-31002', 'CUR'), ('310-31003', 'CON')]:
                out[table + ':' + code] = clean(censtatd_hk.selection(
                    table, sv, 'HK$ million', 'Q', {'GDP_COMPONENT': code})[1])
    elif geo == 'JP':
        for item in ('private_consumption', 'government_consumption', 'fixed_capital'):
            for basis in ('nominal', 'real'):
                key = item + '_' + basis
                out[key] = clean(japan_cabinet.get_series(key)[1])
    return out


def calculate(recipe, source):
    concept = RECIPES[recipe]
    components = list(source.values())
    dates = set.intersection(*map(set, components))
    if concept == GOS:
        net, depreciation = components
        return {d: net[d] + depreciation[d] for d in dates}
    if concept == RATE:
        saving, income, pension = components
        return {d: 100 * saving[d] / (income[d] + pension[d]) for d in dates}
    pairs = list(zip(components[::2], components[1::2], strict=True))
    if recipe == 'BE_investment':
        cp, pyp = [{d: pairs[0][i][d] - pairs[1][i][d] for d in dates} for i in (0, 1)]
        result = {'2020-01-01': cp['2020-01-01']}
        for d in sorted(dates):
            if d > '2020-01-01':
                prev = str(int(d[:4]) - 1) + '-01-01'
                result[d] = result[prev] * pyp[d] / cp[prev]
        for d in sorted(dates, reverse=True):
            if d < '2020-01-01':
                nxt = str(int(d[:4]) + 1) + '-01-01'
                result[d] = result[nxt] * cp[d] / pyp[nxt]
        return result
    return volumes(pairs, [1, -1] if concept == NRI else [1] * len(pairs))


def selection(recipe):
    data = inputs(recipe)
    values = calculate(recipe, data)
    if not values:
        raise ValueError('No overlapping periods')
    evidence = dict(inputs=data, order=list(data), recipe=recipe)
    if RECIPES[recipe] in (FDD, NRI):
        evidence['link_method'] = METHOD
    return sorted(values.items()), evidence
