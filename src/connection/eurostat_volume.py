"""Locally derived quarterly volumes using Eurostat annual overlap."""
from . import eurostat

METHOD = "https://ec.europa.eu/eurostat/cache/metadata/en/namq_10_esms.htm"
RECIPES = {
    "final domestic demand": ("P3", 1),
    "nonresidential fixed investment": ("N111G", -1),
}


def chain(current, previous):
    """Scale previous-year-price quarters so 2020 totals match current prices."""
    def total(series, year):
        try:
            value = sum(series[f"{year}-{month:02d}-01"] for month in (1, 4, 7, 10))
        except KeyError as exc:
            raise ValueError(f"Incomplete overlap year {year}") from exc
        if value <= 0:
            raise ValueError(f"Nonpositive annual total in {year}")
        return value

    years = sorted({int(d[:4]) for d in previous})
    factors = {2020: total(current, 2020) / total(previous, 2020)}
    for year in range(2021, max(years) + 1):
        factors[year] = (factors[year - 1] * total(previous, year - 1)
                         / total(current, year - 1))
    for year in range(2019, min(years) - 1, -1):
        factors[year] = factors[year + 1] * total(current, year) / total(previous, year)
    return {d: v * factors[int(d[:4])] for d, v in previous.items()}


def selection(concept, geo):
    other, sign = RECIPES[concept]
    inputs = []
    aggregates = []
    for unit in ("CP_MNAC", "PYP_MNAC"):
        components = []
        for item in ("P51G", other):
            asset = item == "N111G"
            dataset = "namq_10_an6" if asset else "namq_10_gdp"
            dims = dict(freq="Q", geo=geo, unit=unit, s_adj="NSA")
            dims["asset10" if asset else "na_item"] = item
            rows = eurostat.get_timeseries(dataset, dims)
            values = {d: v for d, v in rows if v is not None}
            inputs.append(dict(dataset=dataset, dimensions=dims, values=values))
            components.append(values)
        left, right = components
        aggregates.append({d: left[d] + sign * right[d] for d in left.keys() & right.keys()})
    values = chain(*aggregates)
    formula = "P51G + P3" if sign == 1 else "P51G - N111G"
    evidence = dict(formula=formula, method=METHOD, inputs=inputs,
                    description="Derived locally before chain linking, annual overlap, 2020 reference, NSA")
    return sorted(values.items()), evidence


def title(concept, geo):
    if concept not in RECIPES or not isinstance(geo, str) or len(geo) != 2 or not geo.isalpha():
        raise ValueError("Expected a volume recipe and a two-letter Eurostat geography")
    return f"Derived from Eurostat: {geo} real {concept}, annual overlap (2020), unadjusted"
