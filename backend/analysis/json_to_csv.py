#!/usr/bin/env python3
"""TEIP chart JSON -> reproducible, provenance-preserving CSV datasets.

No AI calls, no dependencies beyond Python 3.10+. Read individual result JSONs or
all_figures.json; include optional first-three files; emit raw/master and thematic
CSV datasets, indicator metadata, dedup/conflict and validation reports.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from backend.config import PARSED as DEFAULT_PARSED

ROOT = DEFAULT_PARSED
REPORT = "Rapport_Annuel_steg_2015_fr"

# Ordered identifier mapping, grounded in the titles actually seen in STEG 2015.
# The source filename/title remains intact in the provenance registry.
RULES = [
    (
        "electrification_rate",
        "electricity",
        "Taux global d’électrification",
        "%",
        r"taux global d.electrification",
    ),
    (
        "electricity_bt_customers",
        "electricity",
        "Clients électricité basse tension",
        "customers",
        r"nombre de clients electricite basse tension",
    ),
    (
        "gas_low_pressure_customers",
        "gas",
        "Clients gaz basse pression",
        "customers",
        r"clients gaz basse pression",
    ),
    (
        "electricity_sales_total",
        "electricity",
        "Ventes totales d’électricité (y compris extérieur)",
        "GWh",
        r"ventes d.electricite y compris",
    ),
    (
        "gas_utilization",
        "gas",
        "Utilisation du gaz par destinataire",
        "ktep",
        r"utilisations? du gaz",
    ),
    (
        "active_workforce",
        "human_resources",
        "Effectif en activité",
        "employees",
        r"effectif en activite",
    ),
    (
        "electricity_sales_ht",
        "electricity",
        "Ventes électricité haute tension",
        "GWh",
        r"ventes haute tension",
    ),
    (
        "electricity_sales_mt",
        "electricity",
        "Ventes électricité moyenne tension",
        "GWh",
        r"ventes moyenne tension",
    ),
    (
        "electricity_sales_bt",
        "electricity",
        "Ventes électricité basse tension",
        "GWh",
        r"ventes basse tension",
    ),
    (
        "investment_by_activity",
        "finance",
        "Investissements par domaine d’activité",
        "MDT",
        r"(?:evolution des investissements|investissements par domaine)",
    ),
    (
        "turnover_total",
        "finance",
        "Chiffre d’affaires hors taxes",
        "MDT",
        r"chiffre d.affaires hors taxes",
    ),
    (
        "generation_mix_national",
        "electricity",
        "Répartition de la production nationale par équipement",
        "%",
        r"repartition de la production nationale",
    ),
    (
        "peak_load_daily",
        "electricity",
        "Courbe journalière de charge de pointe",
        "MW",
        r"puissance maximale de pointe",
    ),
    (
        "electricity_transmission_network",
        "infrastructure",
        "Longueur du réseau de transport électrique",
        "km",
        r"longueur du reseau de transport electricite",
    ),
    (
        "electricity_network_fault_rate",
        "infrastructure",
        "Défauts réseau électrique / 100 km / an",
        None,
        r"dd 100 km an",
    ),
    (
        "gas_network_fault_rate",
        "infrastructure",
        "Défauts réseau gaz / 100 km / an",
        None,
        r"drr 100 km an",
    ),
    (
        "electricity_sales_share_voltage",
        "electricity",
        "Répartition des ventes par tension",
        "%",
        r"repartition des ventes d.electricite par niveau",
    ),
    (
        "electricity_sales_share_sector",
        "electricity",
        "Répartition des ventes HT/MT par secteur",
        "%",
        r"repartition des ventes ht.mt par secteurs",
    ),
    (
        "gas_supply_by_source",
        "gas",
        "Approvisionnement gaz par source",
        None,
        r"quantites totales de gaz mises",
    ),
    (
        "gas_network_length",
        "gas",
        "Longueur des réseaux gaz",
        "km",
        r"evolution des reseaux gaz",
    ),
    (
        "workforce_headcount",
        "human_resources",
        "Effectifs STEG par statut",
        "employees",
        r"^evolution des effectifs$",
    ),
    (
        "workforce_structure",
        "human_resources",
        "Structure des effectifs",
        "%",
        r"structure de l.effectif",
    ),
    ("remuneration", "human_resources", "Rémunération", None, r"^la remuneration$"),
    (
        "workplace_accident_frequency",
        "human_resources",
        "Taux de fréquence des accidents",
        None,
        r"taux de frequence",
    ),
    (
        "workplace_accident_severity",
        "human_resources",
        "Taux de gravité des accidents",
        None,
        r"taux de gravite",
    ),
    (
        "turnover_structure",
        "finance",
        "Structure du chiffre d’affaires",
        "%",
        r"structure du chiffre d.affaire",
    ),
    (
        "price_index_ht_mt_industry",
        "prices",
        "Indices de prix HT/MT et industrie",
        "index (base 2000=100)",
        r"indices de prix ht.mt et industriels",
    ),
    (
        "price_index_bt_households",
        "prices",
        "Indices de prix BT et consommation familiale",
        "index (base 2000=100)",
        r"indices de prix bt et de consommation",
    ),
    (
        "installed_capacity_mix",
        "electricity",
        "Puissance installée par type de centrale",
        "%",
        r"puissance installee par type de centrale",
    ),
    (
        "electricity_peak_annual",
        "electricity",
        "Évolution de la pointe annuelle",
        "MW",
        r"evolution de la pointe",
    ),
    (
        "electricity_generation_by_equipment",
        "electricity",
        "Production par équipement",
        "GWh",
        r"evolution de la production par type",
    ),
]

OBS_FIELDS = [
    "observation_id",
    "report",
    "report_year",
    "page",
    "indicator_id",
    "indicator_name",
    "domain",
    "year",
    "period_label",
    "period_type",
    "category",
    "series_raw",
    "value",
    "unit",
    "value_original",
    "unit_original",
    "value_kind",
    "conversion_factor",
    "index_base_year",
    "source_image",
    "source_json",
    "chart_type",
    "source_title",
    "validation_status",
    "validation_notes",
    "model_used",
]
MASTER_FIELDS = [
    "observation_id",
    "report",
    "indicator_id",
    "domain",
    "year",
    "period_label",
    "period_type",
    "category",
    "value",
    "unit",
    "index_base_year",
    "value_kind",
    "validation_status",
    "source_count",
    "source_images",
    "source_jsons",
]
SRC_FIELDS = [
    "report",
    "page",
    "source_image",
    "source_json",
    "title",
    "indicator_id",
    "domain",
    "chart_type",
    "analysis_status",
    "data_points",
    "model_used",
    "model_confidence",
    "uncertainty_count",
    "cost_usd",
]
MISSING_FIELDS = [
    "report",
    "page",
    "indicator_id",
    "series",
    "year",
    "source_image",
    "source_json",
    "reason",
    "value_kind",
]
FIGURE_ISSUE_FIELDS = [
    "report",
    "page",
    "indicator_id",
    "source_image",
    "severity",
    "code",
    "affected_observations",
    "detail",
]
ISSUE_FIELDS = [
    "severity",
    "code",
    "report",
    "indicator_id",
    "source_image",
    "source_json",
    "observation_id",
    "detail",
]


def norm(text):
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", text)).strip()


def indicator_for(title):
    s = norm(title)
    for ident, domain, label, unit, pattern in RULES:
        if re.search(pattern, s):
            return ident, domain, label, unit
    return (
        "unmapped_" + re.sub(r"[^a-z0-9]+", "_", s)[:60].strip("_"),
        "unmapped",
        title or "Unknown",
        None,
    )


def csv_write(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as out:
        w = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise ValueError(f"{path}: {exc}") from exc


def load_sources(input_path, extra_paths):
    paths = []
    if input_path.is_file():
        paths = [input_path]
    elif input_path.is_dir():
        preferred = input_path / "all_figures.json"
        if preferred.exists():
            paths = [preferred]
        else:
            paths = sorted(
                p
                for p in input_path.glob("*.json")
                if p.name not in {"run_summary.json", "errors.json", "summary.json"}
            )
    else:
        raise FileNotFoundError(input_path)
    paths.extend(extra_paths)
    records = {}
    for p in paths:
        obj = read_json(p)
        docs = obj if isinstance(obj, list) else [obj]
        for r in docs:
            if not isinstance(r, dict) or not r.get("source_image"):
                continue
            # Successful result takes precedence over failed; later successful wins.
            k = (r.get("report", ""), r["source_image"])
            if k not in records or (
                r.get("status") == "success"
                and records[k][0].get("status") != "success"
            ):
                records[k] = (r, str(p))
    return list(records.values())


def number(x):
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    if x is None:
        return None
    s = str(x).strip().replace("\u202f", "").replace(" ", "")
    if re.fullmatch(r"-?\d+(?:,\d+)?", s):
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def format_number(value):
    text = f"{value:.12f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def unit_convert(value, raw_unit, standard, ident):
    u = norm(raw_unit)
    if str(raw_unit or "").strip() == "%":
        return value, "%", 1.0, ""
    # Dimensionless statistical indices are not percentages; their base year is metadata.
    if (standard or "").startswith("index") and (
        u
        in (
            "index",
            "indice",
            "indices",
            "index base 100",
            "base 100",
            "index (base 100 = 2000)",
            "index (base 100)",
        )
        or u.startswith("index (base")
    ):
        return value, "index", 1.0, ""
    if not u and standard and standard not in ("employees", "customers"):
        # Source lacks a unit, but model's heading might disclose it. Do not impute silently.
        return value, "", 1.0, "missing source unit"
    if standard == "customers":
        if u in ("millions", "million", "mio"):
            return value * 1000000, "customers", 1000000.0, ""
        if u in ("milliers", "thousands", "thousand", "k"):
            return value * 1000, "customers", 1000.0, ""
        if u in ("customers", "clients", "nombre", "count"):
            return value, "customers", 1.0, ""
        return value, raw_unit or "", 1.0, "ambiguous customer unit"
    if standard == "employees":
        if u in (
            "count",
            "nombre",
            "employees",
            "employes",
            "persons",
            "personnes",
            "",
        ):
            return value, "employees", 1.0, ""
    if standard == "GWh" and u == "gwh":
        return value, "GWh", 1.0, ""
    if standard == "MDT" and u == "mdt":
        return value, "MDT", 1.0, ""
    if standard == "km" and u in ("km", "kilometres", "kilometers"):
        return value, "km", 1.0, ""
    if standard == "ktep" and u == "ktep":
        return value, "ktep", 1.0, ""
    if standard == "%" and u in ("", "percentage", "percent", "pourcentage"):
        return value, "%" if u else "", 1.0, "missing source unit" if not u else ""
    if standard == "%" and u == "":
        return value, "", 1.0, "missing source unit"
    if standard == "%" and u == "":
        return value, "", 1.0, "missing source unit"
    if standard and u and norm(standard) == u:
        return value, standard, 1.0, ""
    return (
        value,
        raw_unit or "",
        1.0,
        "unit must be reviewed" if standard else "unresolved unit",
    )


def label_parts(dp, ident):
    series = str(dp.get("series") or "").strip()
    label = str(dp.get("category_or_time") or "").strip()
    year = None
    period_label = ""
    period_type = "snapshot"
    # Some charts swap axes: year is in the series field and voltage class in category.
    if re.fullmatch(r"(?:19|20)\d{2}", label):
        year = int(label)
        period_type = "year"
    elif re.fullmatch(r"(?:19|20)\d{2}", series):
        year = int(series)
        series, label = label, series
        period_type = "year"
    elif re.fullmatch(r"(?:19|20)\d{2}-\d{2}-\d{2}", series):
        period_label = series
        series = label
        period_type = "date"
    else:
        if label.lower() not in (
            "none",
            "null",
            "",
            "sector",
            "staff category",
            "voltage level",
            "puissance installee",
        ):
            period_label = label
            period_type = "category"
    if ident == "peak_load_daily":
        # Peak/trough categories should not be misread as years.
        period_label = (str(dp.get("series") or "") + " / " + label).strip(" /")
        period_type = "event"
        year = None
    if ident == "electricity_transmission_network":
        # voltage grades are category, time comes from series when numeric.
        if year is not None:
            series = str(dp.get("category_or_time") or "")
    if ident in (
        "gas_utilization",
        "generation_mix_national",
        "workforce_structure",
        "turnover_structure",
        "electricity_sales_share_sector",
        "electricity_sales_share_voltage",
        "installed_capacity_mix",
    ):
        series = str(dp.get("series") or "")
        period_label = "" if ident != "gas_utilization" else period_label
    return year, period_label, period_type, series


def make_issue(severity, code, record, ident, origin, obs_id, detail):
    return dict(
        severity=severity,
        code=code,
        report=record.get("report", ""),
        indicator_id=ident,
        source_image=record.get("source_image", ""),
        source_json=origin,
        observation_id=obs_id,
        detail=detail,
    )


def transform(records, report_year):
    raw = []
    sources = []
    issues = []
    missing = []
    for record, origin in sorted(
        records, key=lambda r: (r[0].get("page") or 0, r[0].get("source_image", ""))
    ):
        analysis = (
            record.get("analysis") if isinstance(record.get("analysis"), dict) else None
        )
        title = (
            record.get("title_from_filename")
            or (analysis or {}).get("title")
            or record.get("source_image", "")
        )
        ident, domain, indicator_name, standard = indicator_for(title)
        points = (analysis or {}).get("data_points") or []
        if not points and (analysis or {}).get("visible_values"):
            points = [
                dict(
                    series=q.get("series"),
                    category_or_time=q.get("category"),
                    value=q.get("value"),
                    unit=q.get("unit"),
                    value_kind="explicit_label",
                    notes=q.get("evidence"),
                )
                for q in analysis["visible_values"]
                if isinstance(q, dict)
            ]
        sources.append(
            dict(
                report=record.get("report", ""),
                page=record.get("page"),
                source_image=record.get("source_image", ""),
                source_json=origin,
                title=title,
                indicator_id=ident,
                domain=domain,
                chart_type=(analysis or {}).get("figure_type", ""),
                analysis_status=record.get("status", "unknown"),
                data_points=len(points),
                model_used=record.get("model_used", ""),
                model_confidence=(analysis or {}).get("confidence", ""),
                uncertainty_count=len((analysis or {}).get("uncertainties") or []),
                cost_usd=(record.get("usage") or {}).get("cost", ""),
            )
        )
        if not analysis:
            issues.append(
                make_issue(
                    "high",
                    "analysis_missing",
                    record,
                    ident,
                    origin,
                    "",
                    "Model did not return usable JSON",
                )
            )
            continue
        if domain == "unmapped":
            issues.append(
                make_issue(
                    "medium",
                    "unknown_indicator",
                    record,
                    ident,
                    origin,
                    "",
                    "Title does not match an indicator mapping",
                )
            )
        if analysis.get("uncertainties") or []:
            issues.append(
                make_issue(
                    "medium",
                    "model_uncertainty",
                    record,
                    ident,
                    origin,
                    "",
                    "Model reported uncertainties; examine source JSON",
                )
            )
        if not points:
            issues.append(
                make_issue(
                    "medium",
                    "no_data_points",
                    record,
                    ident,
                    origin,
                    "",
                    "No numerical data points available",
                )
            )
        for idx, dp in enumerate(points, 1):
            if not isinstance(dp, dict):
                continue
            obs_id = f"{Path(record.get('source_image', '')).stem}__{idx:03d}"
            value = number(dp.get("value"))
            if value is None:
                reason = "missing_value" if dp.get("value") is None else "invalid_value"
                issues.append(
                    make_issue(
                        "medium",
                        reason,
                        record,
                        ident,
                        origin,
                        obs_id,
                        f"Value {dp.get('value')!r} is not numerical",
                    )
                )
                missing.append(
                    dict(
                        report=record.get("report", ""),
                        page=record.get("page"),
                        indicator_id=ident,
                        series=dp.get("series") or "",
                        year=dp.get("category_or_time") or "",
                        source_image=record.get("source_image", ""),
                        source_json=origin,
                        reason=reason,
                        value_kind=dp.get("value_kind") or "",
                    )
                )
                continue
            year, period_label, period_type, category = label_parts(dp, ident)
            # Distinguish source report year from observation year. No extrapolated years.
            if (
                ident
                in (
                    "gas_utilization",
                    "generation_mix_national",
                    "workforce_structure",
                    "turnover_structure",
                    "electricity_sales_share_sector",
                    "electricity_sales_share_voltage",
                    "installed_capacity_mix",
                )
                and year is None
            ):
                period_type = "report_snapshot"
                year = report_year
            raw_unit = dp.get("unit") or ""
            converted, unit, factor, unit_note = unit_convert(
                value, raw_unit, standard, ident
            )
            if standard == "%" and not raw_unit:
                chart_units = [norm(u) for u in (analysis.get("units") or [])]
                if (
                    "%" in str(title)
                    or any(
                        u in ("percentage", "percent", "pourcentage")
                        for u in chart_units
                    )
                    or "%" in (analysis.get("units") or [])
                ):
                    unit = "%"
                    unit_note = (
                        "percent unit inferred from chart title or chart-level metadata"
                    )
            index_base_year = (
                2000
                if (standard or "").startswith("index")
                and unit == "index"
                and ("2000" in norm(title) or "2000" in norm(standard))
                else ""
            )
            notes = []
            if unit_note:
                notes.append(unit_note)
            if ident == "electricity_sales_share_sector" and unit != "%":
                notes.append(
                    "source chart title mentions GWh but values are percentages; confirm chart"
                )
            if ident in (
                "remuneration",
                "electricity_network_fault_rate",
                "gas_network_fault_rate",
                "workplace_accident_frequency",
                "workplace_accident_severity",
            ):
                notes.append(
                    "indicator unit or precise statistical definition requires source verification"
                )
            if period_type == "report_snapshot":
                notes.append(
                    "report_year used as snapshot period; verify chart reference year"
                )
            if period_type == "event":
                notes.append(
                    "event chart; do not interpret events as an annual time series"
                )
            if ident == "investment_by_activity" and year is None:
                notes.append("investment entry is missing year")
            if unit_note:
                issues.append(
                    make_issue(
                        "medium",
                        "unit_review",
                        record,
                        ident,
                        origin,
                        obs_id,
                        unit_note,
                    )
                )
            if ident == "electricity_sales_share_sector":
                issues.append(
                    make_issue(
                        "medium",
                        "chart_title_unit_mismatch",
                        record,
                        ident,
                        origin,
                        obs_id,
                        "Title says GWh; data point is a percentage; use percentage in CSV",
                    )
                ) if unit != "%" else None
            if period_type == "event":
                issues.append(
                    make_issue(
                        "medium",
                        "complex_period",
                        record,
                        ident,
                        origin,
                        obs_id,
                        "Daily peak curve; preserve event labels rather than fabricate time-series years",
                    )
                )
            raw.append(
                dict(
                    observation_id=obs_id,
                    report=record.get("report", ""),
                    report_year=report_year,
                    page=record.get("page"),
                    indicator_id=ident,
                    indicator_name=indicator_name,
                    domain=domain,
                    year=year if year is not None else "",
                    period_label=period_label,
                    period_type=period_type,
                    category=category,
                    series_raw=dp.get("series") or "",
                    value=format_number(converted),
                    unit=unit,
                    value_original=format_number(value),
                    unit_original=raw_unit,
                    value_kind=dp.get("value_kind") or "unspecified",
                    conversion_factor=f"{factor:g}",
                    index_base_year=index_base_year,
                    source_image=record.get("source_image", ""),
                    source_json=origin,
                    chart_type=analysis.get("figure_type", ""),
                    source_title=title,
                    validation_status="pending_review",
                    validation_notes="; ".join(notes),
                    model_used=record.get("model_used", ""),
                )
            )
    return raw, sources, issues, missing


def make_master(raw, issues):
    groups = defaultdict(list)
    for r in raw:
        # Do not unify unknown periods across unrelated charts.
        key = (
            r["report"],
            r["indicator_id"],
            str(r["year"]),
            r["period_label"],
            r["period_type"],
            norm(r["category"]),
            r["unit"],
            r.get("index_base_year", ""),
        )
        groups[key].append(r)
    master = []
    for key, items in sorted(groups.items(), key=lambda x: str(x[0])):
        values = {str(x["value"]) for x in items}
        status = "needs_review" if len(values) > 1 else "pending_review"
        x = items[0]
        if len(values) > 1:
            issues.append(
                dict(
                    severity="high",
                    code="conflicting_duplicate",
                    report=x["report"],
                    indicator_id=x["indicator_id"],
                    source_image="; ".join(i["source_image"] for i in items),
                    source_json="; ".join(i["source_json"] for i in items),
                    observation_id="; ".join(i["observation_id"] for i in items),
                    detail=f"Conflicting values: {sorted(values)}",
                )
            )
        master.append(
            dict(
                observation_id=x["observation_id"],
                report=x["report"],
                indicator_id=x["indicator_id"],
                domain=x["domain"],
                year=x["year"],
                period_label=x["period_label"],
                period_type=x["period_type"],
                category=x["category"],
                value=x["value"] if len(values) == 1 else "",
                unit=x["unit"],
                index_base_year=x.get("index_base_year", ""),
                value_kind=x["value_kind"],
                validation_status=status,
                source_count=len(items),
                source_images=" | ".join(
                    dict.fromkeys(i["source_image"] for i in items)
                ),
                source_jsons=" | ".join(dict.fromkeys(i["source_json"] for i in items)),
            )
        )
    return master


def create_catalog(master, sources):
    grouped = defaultdict(list)
    for r in master:
        grouped[r["indicator_id"]].append(r)
    catalog = []
    lookup = {r[0]: (r[1], r[2], r[3]) for r in RULES}
    for ident, items in sorted(grouped.items()):
        domain, label, declared = lookup.get(ident, (items[0]["domain"], ident, None))
        years = sorted({int(x["year"]) for x in items if str(x["year"]).isdigit()})
        units = sorted({x["unit"] for x in items if x["unit"]})
        catalog.append(
            dict(
                indicator_id=ident,
                indicator_name=label,
                domain=domain,
                expected_unit=declared or "",
                observed_units=" | ".join(units),
                year_min=years[0] if years else "",
                year_max=years[-1] if years else "",
                observation_count=len(items),
                categories=len({x["category"] for x in items}),
                validation_status="pending_review",
            )
        )
    return catalog


def export(input_path, extra, output, report_year):
    records = load_sources(input_path, extra)
    raw, sources, issues, missing = transform(records, report_year)
    master = make_master(raw, issues)
    catalog = create_catalog(master, sources)
    csv_write(output / "master" / "raw_observations.csv", OBS_FIELDS, raw)
    csv_write(output / "master" / "observations.csv", MASTER_FIELDS, master)
    csv_write(
        output / "master" / "indicators.csv",
        [
            "indicator_id",
            "indicator_name",
            "domain",
            "expected_unit",
            "observed_units",
            "year_min",
            "year_max",
            "observation_count",
            "categories",
            "validation_status",
        ],
        catalog,
    )
    csv_write(output / "master" / "sources.csv", SRC_FIELDS, sources)
    csv_write(output / "quality" / "validation_issues.csv", ISSUE_FIELDS, issues)
    csv_write(output / "quality" / "missing_values.csv", MISSING_FIELDS, missing)
    grouped_issues = defaultdict(list)
    for issue in issues:
        key = (
            issue["report"],
            issue["source_image"],
            issue["indicator_id"],
            issue["severity"],
            issue["code"],
        )
        grouped_issues[key].append(issue)
    figure_issues = []
    page_by_image = {(x["report"], x["source_image"]): x["page"] for x in sources}
    for (report, image, indicator, severity, code), rows in sorted(
        grouped_issues.items()
    ):
        figure_issues.append(
            dict(
                report=report,
                page=page_by_image.get((report, image), ""),
                indicator_id=indicator,
                source_image=image,
                severity=severity,
                code=code,
                affected_observations=len(
                    {r["observation_id"] for r in rows if r["observation_id"]}
                ),
                detail=rows[0]["detail"],
            )
        )
    csv_write(
        output / "quality" / "figure_issues.csv", FIGURE_ISSUE_FIELDS, figure_issues
    )
    csv_write(
        output / "quality" / "failed_analyses.csv",
        SRC_FIELDS,
        [s for s in sources if s["analysis_status"] != "success"],
    )
    by_indicator = defaultdict(list)
    for x in master:
        by_indicator[x["indicator_id"]].append(x)
    for ident, rows in by_indicator.items():
        domain = rows[0]["domain"]
        # Preserve same long-format fields in every domain so cross-report merging is deterministic.
        csv_write(output / "datasets" / domain / (ident + ".csv"), MASTER_FIELDS, rows)
    summary = dict(
        generated_at=datetime.now(timezone.utc).isoformat(),
        source_records=len(records),
        successful_sources=sum(s["analysis_status"] == "success" for s in sources),
        failed_sources=sum(s["analysis_status"] != "success" for s in sources),
        raw_observations=len(raw),
        deduplicated_observations=len(master),
        duplicates_consolidated=len(raw) - len(master),
        indicators=len(catalog),
        files_per_indicator=len(by_indicator),
        issues_by_code=dict(Counter(i["code"] for i in issues)),
        missing_values=len(missing),
        figure_issue_groups=len(figure_issues),
        output=str(output),
    )
    (output / "quality").mkdir(parents=True, exist_ok=True)
    (output / "quality" / "conversion_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return summary


def main():
    p = argparse.ArgumentParser(
        description="Convert TEIP figure analyses to validated-stage CSV datasets without any API calls."
    )
    p.add_argument(
        "--input", help="Path to all_figures.json or folder of individual JSON files"
    )
    p.add_argument("--report", default=REPORT, help="Report directory name")
    p.add_argument("--root", default=str(ROOT), help="reports_parsed root")
    p.add_argument(
        "--extra",
        action="append",
        default=[],
        help="An additional JSON file, e.g. one of the 3 previously analyzed figures (repeat)",
    )
    p.add_argument(
        "--output",
        help="Target output directory (default: reports_parsed/<report>/database)",
    )
    p.add_argument(
        "--report-year",
        type=int,
        default=2015,
        help="Only used to label report-snapshot category charts; not a substitute for year labels",
    )
    args = p.parse_args()
    base = Path(args.root) / args.report
    input_path = (
        Path(args.input)
        if args.input
        else base / "figures_filtered" / "vlm_analysis" / "all_figures.json"
    )
    extras = [Path(x) for x in args.extra]
    bundled = Path(__file__).resolve().parent / "initial_three"
    if bundled.is_dir():
        extras.extend(sorted(bundled.glob("*.json")))
    output = Path(args.output) if args.output else base / "database"
    try:
        result = export(input_path, extras, output, args.report_year)
    except Exception as exc:
        print("ERROR:", exc, file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
