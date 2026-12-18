"""Provider metadata and evidence for series classification."""

import re
from . import us_direct, publishers
import json

from . import censtatd_hk, singstat_sg, stats_nz_headline, stats_nz, statistik_at, ine_pt, cso_ie, eurostat, statfin, statbank_dk, pxweb, cbs_nl, destatis_de, ine_es, insee_fr, istat_it, australia_abs, canada_statcan, japan_estat, uk_ons, us_fred, swiss_fso, seco_ch, statbel_be, nbb_be, ecb, bis, oecd, imf
from . import pwt_capital, derived_accounts, eurostat_volume, destatis_sector, japan_cabinet, abs_release, istat_release, ssb_release, insee_release, statistik_at_sector


def _statcan_object(result):
    if result["status"] != "SUCCESS":
        raise ValueError(f"Statistics Canada metadata request failed: {result['status']}")
    return result["object"]


def _canadian(params):
    pid = params["product_id"]
    key = {"productId": pid, "coordinate": params["coordinate"]}
    info = _statcan_object(canada_statcan.get_series_metadata([key])[0])
    cube = _statcan_object(canada_statcan.get_cube_metadata([{"productId": pid}])[0])
    codes = _statcan_object(canada_statcan.get_code_definitions())
    coordinate = info["coordinate"].split(".")
    dimensions = {}
    for dim in cube["dimension"]:
        selected = coordinate[dim["dimensionPositionId"] - 1]
        dimensions[dim["dimensionNameEn"]] = next(
            m["memberNameEn"] for m in dim["member"] if str(m["memberId"]) == selected
        )

    def decode(group, code, label):
        return next((r[label] for r in codes[group] if r[code] == info[code]), None)

    adjustment = dimensions.get("Seasonal adjustment")
    if not adjustment and dimensions.get("Data type") in ("Seasonally adjusted", "Unadjusted"):
        adjustment = dimensions["Data type"]
    return dict(series_id=f"v{info['vectorId']}", name_from_provider=info["SeriesTitleEn"],
                geography=dimensions.get("Geography"), seasonal_adjustment=adjustment,
                frequency=decode("frequency", "frequencyCode", "frequencyDescEn"),
                unit=decode("uom", "memberUomCode", "memberUomEn"),
                scalar_unit=decode("scalar", "scalarFactorCode", "scalarFactorDescEn"),
                evidence={"table": cube["cubeTitleEn"], "dimensions": dimensions, "series": info})


def _japanese(params):
    code, cycle, region, seasonal = (params[k] for k in ("indicator_code", "cycle", "regionalrank", "seasonal"))
    payload = japan_estat.get_metadata(code, cycle, region)
    indicators = payload["GET_META_INDICATOR_INF"]["METADATA_INF"]["CLASS_INF"]["CLASS_OBJ"]
    indicator = next(i for i in indicators if i["@code"] == code)
    variant = next(v for v in indicator["CLASS"] if v["cycle"]["@code"] == cycle
                   and v["RegionalRank"]["@code"] == region and v["IsSeasonal"]["@code"] == seasonal)
    return dict(series_id="/".join((code, cycle, region, seasonal)), name_from_provider=indicator["@name"],
                geography=variant["RegionalRank"]["@name"], frequency=variant["cycle"]["@name"],
                seasonal_adjustment=variant["IsSeasonal"]["@name"], unit=variant.get("@unit"),
                evidence={"variant": variant, "details": indicator.get("details")})


def get_metadata(agency, *, downloaded=None, **parameters):
    """Resolve a discovery hit. Optionally attach the matching download's latest observation."""
    identifier = {"agency": agency, **parameters}
    if downloaded is not None and downloaded["parameters"] != identifier:
        raise ValueError("Download parameters must match the requested series")
    providers = {"cbs_nl": "Statistics Netherlands", "ons": "Office for National Statistics", "statcan": "Statistics Canada",
                 "estat": "e-Stat", "fred": "FRED", "abs": "Australian Bureau of Statistics", "destatis": "Federal Statistical Office of Germany", "ine_es": "National Statistics Institute of Spain", "insee_fr": "National Institute of Statistics and Economic Studies of France", "istat_it": "Italian National Institute of Statistics"}
    providers.update({"statistik_at": "Statistics Austria", "ine_pt": "Statistics Portugal"})
    providers["cso_ie"] = "Central Statistics Office Ireland"
    providers["swiss_fso"] = "Swiss Federal Statistical Office"
    providers["derived_accounts"] = "Local national accounts calculation"
    providers["eurostat_derived"] = "Local calculation from Eurostat"
    providers["eurostat"] = "Eurostat"
    providers["statfin"] = "Statistics Finland"
    providers["statbank_dk"] = "Statistics Denmark"
    providers.update({"scb": "Statistics Sweden", "ssb": "Statistics Norway"})
    providers["imf"] = "International Monetary Fund"
    providers["oecd"] = "Organisation for Economic Co-operation and Development"
    providers["bis"] = "Bank for International Settlements"
    providers["ecb"] = "European Central Bank"
    providers["nbb_be"] = "National Bank of Belgium"
    providers["statbel_be"] = "Statbel"
    providers["censtatd"] = "Census and Statistics Department of Hong Kong"
    providers["singstat"] = "Singapore Department of Statistics"
    providers["stats_nz"] = "Stats NZ"
    providers["seco"] = "State Secretariat for Economic Affairs"
    providers["japan_cabinet"] = "Cabinet Office of Japan"
    providers.update(publishers.NAMES)
    providers.update(us_direct.NAMES)
    if agency not in providers:
        raise ValueError(f"Unknown agency: {agency}")
    fields = dict(provider=providers[agency], identifier_to_api=identifier, concept=None,
                  geography=None, seasonal_adjustment=None, unit=None, scalar_unit=None,
                  nominal=None, flow=None, last_downloaded=None, last_date=None, last_value=None)
    if "publisher_key" in parameters:
        fields.update(publishers.metadata(agency, **parameters))
    elif agency in us_direct.NAMES:
        fields.update(us_direct.metadata(agency, **parameters))
    elif agency == "japan_cabinet":
        spec, _, evidence = japan_cabinet.get_series(**parameters)
        rate = spec['concept'] == 'household saving rate'
        fields.update(series_id=parameters['headline_series'], name_from_provider=spec['title'],
                      geography='Japan', frequency='quarterly', concept=spec['concept'],
                      seasonal_adjustment='seasonally_adjusted', unit='percent' if rate else 'JPY',
                      scalar_unit=1 if rate else 1000000000, price_basis=spec['basis'],
                      stock_flow='not_applicable' if rate else 'flow', measure_type='rate' if rate else 'level',
                      annualization='not_applicable' if rate else 'annual_rate',
                      reference_period=evidence.get('reference_period'), evidence=evidence)
        if parameters['headline_series'] == 'private_consumption_deflator':
            fields.update(unit='index', scalar_unit=1, measure_type='index',
                          stock_flow='not_applicable', annualization='not_applicable')
        if parameters['headline_series'] == japan_cabinet.SURPLUS:
            fields.update(frequency='annual', seasonal_adjustment='not_seasonally_adjusted',
                          annualization='not_annualized')
    elif agency == "censtatd":
        title, _, evidence = censtatd_hk.selection(**parameters)
        fields.update(series_id=censtatd_hk.identifier(**parameters), name_from_provider=title,
                      frequency={'Y': 'annual', 'Q': 'quarterly', 'M': 'monthly', 'M3M': 'monthly'}.get(parameters['freq']),
                      evidence=evidence)
    elif agency == "singstat":
        info, row = singstat_sg.metadata(**parameters)
        adjustment = {'non-seasonally adjusted': 'not_seasonally_adjusted', 'seasonally adjusted': 'seasonally_adjusted'}.get((info.get('adjustmentType') or '').casefold())
        unit = 'percent' if (row.get('uoM') or '').casefold() in ('per cent', 'percent', '%') else None
        fields.update(series_id=f"{parameters['resource_id']}:{parameters['series_no']}",
                      name_from_provider=info['title'] + ' · ' + row['rowText'],
                      frequency=(info.get('frequency') if (info.get('frequency') or '').casefold() in ('daily', 'weekly', 'monthly', 'quarterly', 'annual') else None), seasonal_adjustment=adjustment, unit=unit,
                      evidence={'table': {k: v for k, v in info.items() if k != 'row'}, 'series': row})
    elif agency == "stats_nz" and 'headline_series' in parameters:
        spec, _, evidence = stats_nz_headline.get_series(**parameters)
        fields.update(series_id='headline:' + parameters['headline_series'], name_from_provider=spec['title'],
                      geography='New Zealand', frequency='quarterly', concept=spec['concept'],
                      seasonal_adjustment=spec['seasonal_adjustment'], unit=spec['unit'],
                      scalar_unit=spec.get('scalar_unit'), price_basis=spec.get('price_basis'),
                      stock_flow=spec.get('stock_flow'), measure_type=spec['measure_type'], evidence=evidence)
    elif agency == "stats_nz":
        info, dimensions, rows = stats_nz.single_series(**parameters)
        labels = [d['codes'].get(dimensions[d['id']], dimensions[d['id']]) for d in info['dimensions'] if d['id'] in dimensions]
        fields.update(series_id=f"{parameters['flow_id']}:{parameters['version']}:{parameters['key']}",
                      name_from_provider=' · '.join([info['title'], *labels]), frequency=None,
                      evidence={'dataflow': info, 'dimensions': dimensions,
                                'observation': max(rows, key=lambda r: stats_nz.period_date(r['TIME_PERIOD'])) if rows else None})
    elif agency == "statistik_at" and 'release_series' in parameters:
        spec, _, evidence = statistik_at_sector.get_series(**parameters)
        rate = spec['concept'] == 'household saving rate'
        fields.update(series_id='release:' + parameters['release_series'], name_from_provider=spec['title'],
                      geography='Austria', frequency='quarterly', concept=spec['concept'],
                      seasonal_adjustment='seasonally_adjusted', unit='percent' if rate else 'EUR',
                      scalar_unit=1 if rate else 1000000, price_basis='not_applicable' if rate else 'nominal',
                      stock_flow='not_applicable' if rate else 'flow', measure_type='rate' if rate else 'level',
                      annualization='not_applicable' if rate else 'not_annualized', evidence=evidence)
    elif agency in ("statistik_at", "ine_pt"):
        connector = statistik_at if agency == "statistik_at" else ine_pt
        title, evidence, _, frequency = connector.selection(**parameters)
        fields.update(series_id=connector.identifier(**parameters), name_from_provider=title,
                      frequency=frequency, evidence=evidence)
    elif agency == "cso_ie":
        title, evidence = cso_ie.selection(**parameters)
        fields.update(series_id=cso_ie.identifier(**parameters), name_from_provider=title,
                      frequency=None, evidence=evidence)
    elif agency == "imf":
        fields.update(imf.metadata(**parameters))
    elif agency == "oecd":
        fields.update(oecd.metadata(**parameters))
    elif agency == "bis":
        fields.update(bis.metadata(**parameters))
    elif agency == "ecb":
        info, selected, rows = ecb.single_series(**parameters)
        labels = {d['id']: d['codes'].get(selected[d['id']], selected[d['id']]) for d in info['dimensions']}
        fields.update(series_id=f"{parameters['flow_id']}:{parameters['version']}:{parameters['key']}",
                      name_from_provider=' · '.join([info['title'], *labels.values()]), frequency=None,
                      evidence={'dataflow': info, 'dimensions': selected, 'labels': labels,
                                'observation': max(rows, key=lambda r: ecb.period_date(r['TIME_PERIOD']))})
    elif agency == "nbb_be":
        info, selected, rows = nbb_be.single_series(**parameters)
        flow = info['structure'].get('dataflows', [{}])[0]
        labels = {}
        for key, code in selected.items():
            labels[key] = next((c.get('name', code) for c in nbb_be.get_codes(info, key) if c['id'] == code), code)
        title = ' · '.join([flow.get('name', parameters['flow_id']), *labels.values()])
        fields.update(series_id=f"{parameters['agency_id']}:{parameters['flow_id']}:{parameters['version']}:{parameters['key']}",
                      name_from_provider=title, frequency=None,
                      evidence={'dataflow': flow, 'dimensions': selected, 'labels': labels,
                                'observation': max(rows, key=lambda r: nbb_be.period_date(r['TIME_PERIOD']))})
    elif agency == "statbel_be":
        title, _, evidence, _, frequency = statbel_be.selection(**parameters)
        fields.update(series_id=statbel_be.identifier(**parameters), name_from_provider=title,
                      frequency=frequency, evidence=evidence)
    elif agency == "derived_accounts" and parameters.get("recipe") == pwt_capital.KEY:
        _, evidence = pwt_capital.selection(**parameters)
        fields.update(series_id=pwt_capital.KEY, name_from_provider=pwt_capital.TITLE,
                      geography="Hong Kong", concept=pwt_capital.CONCEPT, frequency="annual",
                      unit="index", scalar_unit=1, measure_type="index", reference_period="2021",
                      seasonal_adjustment="not_seasonally_adjusted", price_basis="real",
                      stock_flow="not_applicable", annualization="not_applicable", evidence=evidence)
    elif agency == "derived_accounts":
        _, evidence = derived_accounts.selection(**parameters)
        fields.update(series_id=parameters["recipe"], evidence=evidence, **derived_accounts.describe(**parameters))
    elif agency == "eurostat_derived":
        title = eurostat_volume.title(**parameters)
        _, evidence = eurostat_volume.selection(**parameters)
        fields.update(series_id=parameters["geo"] + ":" + parameters["concept"].replace(" ", "_"),
                      name_from_provider=title, frequency="quarterly", concept=parameters["concept"],
                      price_basis="real", reference_period="2020", seasonal_adjustment="not_seasonally_adjusted",
                      scalar_unit=1000000, evidence=evidence)
    elif agency == "eurostat":
        title, evidence = eurostat.metadata(**parameters)
        fields.update(series_id=eurostat.identifier(**parameters), name_from_provider=title,
                      frequency=None, unit=None, evidence=evidence)
    elif agency == "statfin":
        title, evidence, _ = statfin.selection(**parameters)
        fields.update(series_id=statfin.identifier(**parameters), name_from_provider=title,
                      frequency=None, unit=None, evidence=evidence)
    elif agency == "statbank_dk":
        title, evidence, _ = statbank_dk.selection(**parameters)
        fields.update(series_id=statbank_dk.identifier(**parameters), name_from_provider=title,
                      frequency=None, unit=evidence.get("unit"), evidence=evidence)
    elif agency == "ssb" and 'release_series' in parameters:
        spec, _, evidence = ssb_release.get_series(**parameters)
        fields.update(series_id='release:' + parameters['release_series'], name_from_provider=spec['title'],
                      geography='Norway', frequency='quarterly', concept=spec['concept'],
                      seasonal_adjustment='seasonally_adjusted', unit='NOK', scalar_unit=1000000,
                      price_basis='nominal', stock_flow='flow', measure_type='level',
                      annualization='not_annualized', evidence=evidence)
    elif agency in ("scb", "ssb"):
        title, evidence, _ = pxweb.selection("SE" if agency == "scb" else "NO", **parameters)
        metrics = evidence.get("role", {}).get("metric", [])
        unit = None
        if len(metrics) == 1 and metrics[0] in parameters["dimensions"]:
            metric = metrics[0]
            unit = evidence["dimension"][metric]["category"].get("unit", {}).get(parameters["dimensions"][metric], {}).get("base")
        fields.update(series_id=pxweb.identifier(**parameters), name_from_provider=title,
                      frequency=None, unit=unit, evidence=evidence)
    elif agency == "seco":
        title, evidence = seco_ch.metadata(**parameters)
        unit_label = (evidence.get("unit") or {}).get("en", "")
        fields.update(series_id=":".join(parameters[d] for d in seco_ch.DIMENSIONS),
                      name_from_provider=title, geography="Switzerland", frequency="quarterly",
                      seasonal_adjustment={"na": "not_seasonally_adjusted", "nasa": "not_seasonally_adjusted",
                                           "csa": "seasonally_adjusted", "cssa": "seasonally_adjusted"}.get(parameters["seas_adj"]),
                      unit="CHF" if unit_label.startswith("Million Swiss francs") else None,
                      scalar_unit=1000000 if unit_label.startswith("Million Swiss francs") else None,
                      evidence=evidence)
    elif agency == "swiss_fso":
        info, dimensions, rows = swiss_fso.single_series(**parameters)
        flows = info["structure"].get("data", {}).get("dataflows", [])
        title = flows[0].get("name", parameters["flow_id"]) if len(flows) == 1 else parameters["flow_id"]
        fields.update(series_id=f"{parameters['agency_id']}:{parameters['flow_id']}:{parameters['version']}:{parameters['key']}",
                      name_from_provider=" · ".join([title, *dimensions.values()]), frequency=None,
                      evidence={"structure": info["structure"], "dimensions": dimensions,
                                "observation": max(rows, key=lambda row: swiss_fso.period_date(row["TIME_PERIOD"]))})
    elif agency == "cbs_nl":
        title, _, evidence = cbs_nl.selection(**parameters)
        fields.update(series_id=cbs_nl.identifier(**parameters), name_from_provider=title,
                      frequency=parameters.get("frequency"), unit=evidence["measure"].get("Unit"), evidence=evidence)
    elif agency == "istat_it" and 'release_series' in parameters:
        spec, _, evidence = istat_release.get_series(**parameters)
        index = spec['basis'] == 'not_applicable' and spec.get('kind') != 'rate'
        rate = spec.get('kind') == 'rate'
        fields.update(series_id='release:' + parameters['release_series'], name_from_provider=spec['title'],
                      geography='Italy', frequency=spec.get('frequency', 'quarterly'), concept=spec['concept'],
                      seasonal_adjustment='not_seasonally_adjusted' if spec.get('frequency') == 'annual' else 'seasonally_adjusted', unit='percent' if rate else ('index' if index else 'EUR'),
                      scalar_unit=1 if index or rate else 1000000, price_basis=spec['basis'],
                      stock_flow='not_applicable' if index or rate else 'flow', measure_type='rate' if rate else ('index' if index else 'level'),
                      annualization='not_applicable' if index or rate else 'not_annualized',
                      reference_period=evidence.get('reference_period'), evidence=evidence)
    elif agency == "istat_it":
        structure, dimensions, attributes = istat_it.metadata(**parameters)
        fields.update(series_id=f"{parameters['agency_id']}:{parameters['flow_id']}:{parameters['version']}:{parameters['key']}",
                      name_from_provider=" · ".join([structure["title"], *dimensions.values()]),
                      frequency=None, evidence={"dataflow": structure, "dimensions": dimensions, "observation": attributes})
    elif agency == "insee_fr":
        if "release_series" in parameters:
            spec, _, evidence = insee_release.get_series(**parameters)
            fields.update(series_id='release:' + parameters['release_series'], name_from_provider=spec['title'],
                          geography='France', frequency='quarterly', concept=spec['concept'],
                          seasonal_adjustment='seasonally_adjusted', unit='percent', scalar_unit=1,
                          price_basis='not_applicable', stock_flow='not_applicable', measure_type='rate',
                          annualization='not_applicable', evidence=evidence)
        elif "bdm_series_id" in parameters:
            payload = insee_fr.get_bdm_series(parameters["bdm_series_id"])
            series = payload["series"]
            frequency = {"M": "monthly", "T": "quarterly", "A": "annual"}.get(series.get("FREQ"))
            unit = {"POURCENT": "percent", "INDICE": "index"}.get(series.get("UNIT_MEASURE"))
            title = series.get("TITLE_EN") or series.get("TITLE_FR") or parameters["bdm_series_id"]
            adjustment = "seasonally_adjusted" if "CVS" in (series.get("TITLE_FR") or "").upper() else None
            fields.update(series_id=parameters["bdm_series_id"], name_from_provider=title,
                          geography="France", frequency=frequency,
                          seasonal_adjustment=adjustment, unit=unit,
                          scalar_unit=10 ** int(series.get("UNIT_MULT", "0")),
                          concept="unemployment rate" if "unemployment rate" in title.casefold() else None,
                          measure_type="rate" if unit == "percent" else None,
                          annualization="not_applicable" if unit == "percent" else None,
                          stock_flow="not_applicable" if unit == "percent" else None,
                          evidence={"series": series, "observation_count": len(payload["observations"])})
        elif "dataset_id" in parameters:
            dataset_id, filters = parameters["dataset_id"], parameters["filters"]
            observations, _ = insee_fr.dataset_series(dataset_id, filters)
            row = insee_fr._request("catalog/" + dataset_id)
            fields.update(series_id=insee_fr.dataset_identifier(dataset_id, filters),
                          name_from_provider=insee_fr.label(row.get("title")) or dataset_id,
                          frequency=None, evidence={"dataset": row, "selection": observations[0]})
        else:
            row = insee_fr.get_metadata(parameters["series_id"])
            fields.update(series_id=parameters["series_id"], name_from_provider=insee_fr.label(row.get("title")) or parameters["series_id"],
                          frequency=None, evidence=row)
    elif agency == "ine_es":
        row = ine_es.get_metadata(parameters["series_id"])
        frequency = (row.get("Periodicidad") or {}).get("Nombre", "").strip().casefold()
        frequency = frequency if frequency in ("daily", "weekly", "monthly", "quarterly", "annual") else None
        fields.update(series_id=parameters["series_id"], name_from_provider=row["Nombre"],
                      frequency=frequency, evidence=row)
    elif agency == "destatis" and "release_series" in parameters:
        _, evidence = destatis_sector.get_series(**parameters)
        fields.update(series_id="release:" + destatis_sector.KEY, name_from_provider=destatis_sector.TITLE,
                      geography="Germany", frequency="annual", concept="change in inventories",
                      unit="EUR", scalar_unit=1000000000, price_basis="nominal", evidence=evidence)
    elif agency == "destatis":
        row = destatis_de.get_metadata(parameters["series_id"])
        native_id = parameters["series_id"]
        if parameters.get("filters"):
            native_id += ":" + json.dumps(parameters["filters"], sort_keys=True, separators=(",", ":"))
        title = row["Content"]
        if parameters.get("row_labels"):
            native_id += ":" + json.dumps(parameters["row_labels"], separators=(",", ":"))
            title += " · " + " · ".join(parameters["row_labels"])
        fields.update(series_id=native_id, name_from_provider=title,
                      frequency=None, evidence=row)
    elif agency == "abs" and 'release_series' in parameters:
        spec, _, evidence = abs_release.get_series(**parameters)
        fields.update(series_id='release:' + spec['id'], name_from_provider=spec['title'],
                      geography='Australia', frequency='quarterly', concept=spec['concept'],
                      seasonal_adjustment='seasonally_adjusted', unit='AUD', scalar_unit=1000000,
                      price_basis='nominal', stock_flow='flow', measure_type='level',
                      annualization='not_annualized', evidence=evidence)
    elif agency == "abs":
        structure, dimensions, attributes = australia_abs.metadata(**parameters)
        labels = [item["label"] or item["code"] for item in dimensions.values()]
        fields.update(series_id=f"{parameters['flow_id']}:{parameters['version']}:{parameters['key']}",
                      name_from_provider=" · ".join([structure["title"], *labels]),
                      frequency=(dimensions.get("FREQUENCY") or dimensions.get("FREQ") or {}).get("label"),
                      evidence={"dataflow": structure["title"],
                      "dimensions": dimensions, "attributes": attributes})
    elif agency == "statcan":
        fields.update(_canadian(parameters))
    elif agency == "estat":
        fields.update(_japanese(parameters))
    elif agency == "fred":
        row = us_fred.get_series_metadata(parameters["series_id"])
        fields.update(series_id=row["id"], name_from_provider=row["title"], frequency=row["frequency"],
                      seasonal_adjustment=row["seasonal_adjustment"], unit=row["units"], evidence=row)
    else:
        row = uk_ons.get_timeseries_metadata(parameters["uri"])
        desc = row["description"]
        prefix, unit = desc.get("preUnit"), desc.get("unit")
        scale = {"m": "millions", "bn": "billions", "000s": "thousands"}.get(unit)
        fields.update(series_id=parameters["uri"], name_from_provider=desc["title"],
                      frequency=row["frequency"], unit=prefix or (None if scale else unit),
                      scalar_unit=scale, evidence=row)
    unit = fields["unit"] or ""
    scale = re.match(r"^(thousands?|millions?|billions?|trillions?)\s+(?:of\s+)?(.+)$", unit, re.I)
    if scale and not fields["scalar_unit"]:
        fields.update(scalar_unit=scale[1].lower(), unit=scale[2])
    if downloaded is not None:
        fields["last_downloaded"] = downloaded.get("downloaded_at")
        latest = next((row for row in reversed(downloaded["observations"])
                       if row["value"] is not None), None)
        if latest is not None:
            fields.update(last_date=latest["date"], last_value=latest["value"])
    return fields
