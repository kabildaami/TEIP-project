#!/usr/bin/env python3
"""TEIP tables -> existing report database, preserving figure data and table hierarchy.
Python 3.10+; stdlib only. No network/API calls.
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import re
import shutil
import sys
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from backend.config import PARSED as DEFAULT_PARSED

DEFAULT_ROOT = DEFAULT_PARSED
RAW = [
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
    "source_type",
    "table_type",
    "section",
    "row_id",
    "row_label",
    "row_path",
    "parent_row_id",
    "aggregation_role",
    "hierarchy_level",
    "column_id",
    "column_label",
    "column_kind",
    "cell_status",
    "raw_cell",
    "year_basis",
]
MASTER = [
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
    "source_type",
    "table_type",
    "section",
    "row_id",
    "row_label",
    "row_path",
    "parent_row_id",
    "aggregation_role",
    "hierarchy_level",
    "column_id",
    "column_label",
    "column_kind",
    "year_basis",
]
SRC = [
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
    "source_type",
    "table_type",
]
ISS = [
    "severity",
    "code",
    "report",
    "indicator_id",
    "source_image",
    "source_json",
    "observation_id",
    "detail",
]
MISS = [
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
CAT = [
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
]

MAP = [
    ("bilan electricite", "electricity", "electricity_balance", "Bilan électricité"),
    ("bilan gaz", "gas", "gas_balance", "Bilan gaz"),
    (
        "puissance installee",
        "electricity",
        "installed_capacity_by_technology",
        "Puissance installée par équipement",
    ),
    (
        "bilan de l energie injectee",
        "electricity",
        "electricity_injected_balance",
        "Bilan de l’énergie injectée",
    ),
    (
        "production par type d equipement",
        "electricity",
        "electricity_generation_by_equipment",
        "Production par type d’équipement",
    ),
    (
        "consommation de combustibles",
        "gas",
        "power_generation_fuel_consumption",
        "Consommation de combustibles pour production",
    ),
    (
        "reseau de distribution",
        "infrastructure",
        "electricity_distribution_network",
        "Réseau de distribution",
    ),
    (
        "nombre de branchements",
        "infrastructure",
        "network_connections",
        "Nombre de branchements",
    ),
    (
        "qualite de service",
        "infrastructure",
        "network_service_quality",
        "Qualité de service",
    ),
    ("drr et dd", "infrastructure", "network_fault_indicators", "DD et DRR / 100 km"),
    (
        "nombre de clients electricite",
        "electricity",
        "electricity_customer_count",
        "Nombre de clients électricité",
    ),
    (
        "ventes",
        "electricity",
        "electricity_sales_by_voltage",
        "Ventes électricité par tension",
    ),
    ("prelevements de gaz", "gas", "gas_withdrawals_by_source", "Prélèvements de gaz"),
    ("achats gaz", "gas", "gas_purchases", "Achats gaz"),
    (
        "production gaz et condensat",
        "gas",
        "gas_condensate_production",
        "Production gaz et condensat",
    ),
    ("usine g p l", "gas", "gpl_production", "Production GPL"),
    (
        "consommation gaz des centrales",
        "gas",
        "gas_consumption_power_plants",
        "Consommation gaz centrales",
    ),
    (
        "consommation des clients par niveau",
        "gas",
        "gas_consumption_by_pressure",
        "Consommation gaz par pression",
    ),
    (
        "nombre de clients gaz",
        "gas",
        "gas_customer_count_by_pressure",
        "Clients gaz par pression",
    ),
    ("evolution de l effectif", "human_resources", "workforce_headcount", "Effectifs"),
    (
        "mouvement de l effectif",
        "human_resources",
        "workforce_movements",
        "Mouvements des effectifs",
    ),
    (
        "indicateurs de formation",
        "human_resources",
        "training_indicators",
        "Indicateurs de formation",
    ),
    (
        "chiffres d affaires electricite",
        "finance",
        "electricity_turnover",
        "Chiffre d’affaires électricité",
    ),
    ("chiffres d affaires gaz", "finance", "gas_turnover", "Chiffre d’affaires gaz"),
    ("bilan au 31 decembre", "finance", "balance_sheet", "Bilan comptable"),
    ("etat de resultat", "finance", "income_statement", "Compte de résultat"),
    (
        "etat des flux de tresorerie",
        "finance",
        "cash_flow_statement",
        "Flux de trésorerie",
    ),
]


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub("[^a-z0-9]+", " ", s)).strip()


def classify(title):
    n = norm(title)
    for pattern, domain, key, name in MAP:
        if pattern in n:
            return key, domain, name
    return "table_" + re.sub("[^a-z0-9]+", "_", n)[:65].strip("_"), "unmapped", title


def load_json(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def write_csv(p, fields, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def read_csv(p):
    if not p.is_file():
        return []
    with p.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def fmt(v):
    if v is None:
        return ""
    if isinstance(v, int):
        return str(v)
    return f"{v:.12f}".rstrip("0").rstrip(".") if v else "0"


def value_of(cell):
    v = cell.get("value")
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        s = v.strip().replace(" ", "").replace("\u202f", "").replace("\xa0", "")
        if s.startswith("(") and s.endswith(")"):
            s = "-" + s[1:-1]
        s = s.replace(",", ".")
        try:
            return float(s)
        except ValueError:
            return None
    return None


def unit_of(column, analysis):
    u = (column.get("unit") or analysis.get("unit_context") or "").strip()
    m = {
        "gwh": "GWh",
        "mw": "MW",
        "ktep": "ktep",
        "ktm": "kTM",
        "dt": "DT",
        "mdt": "MDT",
        "%": "%",
        "clients": "customers",
        "personnes": "employees",
        "km": "km",
    }
    if column.get("kind") in ("share", "percentage_variation"):
        return "%"
    return m.get(norm(u), u)


def year_of(col, analysis, report_year, columns):
    if col.get("year") is not None:
        return int(col["year"]), "explicit_column"
    kind = col.get("kind") or "value"
    cid = str(col.get("column_id") or "")
    match = re.search(r"(?:19|20)\d{2}", cid)
    if match:
        return int(match.group()), "column_id"
    if kind in ("share", "percentage_share"):
        ids = [
            int(x["year"])
            for x in columns
            if x.get("year") is not None and x.get("kind") in ("year", "value")
        ]
        if len(set(ids)) == 1:
            return ids[0], "single_year_column"
        # Corresponding adjacent share (2024 then 2024_part / 2025 then 2025_part)
        pos = columns.index(col)
        previous = columns[pos - 1] if pos else None
        if (
            previous
            and previous.get("year") is not None
            and previous.get("kind") in ("year", "value")
        ):
            return int(previous["year"]), "adjacent_year_column"
        return None, "ambiguous_share_year"
    if kind in ("absolute_variation", "percentage_variation"):
        ys = sorted(
            {
                int(x["year"])
                for x in columns
                if x.get("year") is not None and x.get("kind") in ("year", "value")
            }
        )
        if len(ys) >= 2:
            return ys[-1], "change_between_" + str(ys[-2]) + "_" + str(ys[-1])
        return None, "ambiguous_change_period"
    if analysis.get("year_context") is not None:
        return int(analysis["year_context"]), "explicit_table_context"
    if report_year:
        return report_year, "report_year_fallback"
    return None, "unknown"


def extract_table(records, report_year):
    raw = []
    sources = []
    issues = []
    missing = []
    for record, origin in sorted(
        records, key=lambda z: (z[0].get("page") or 0, z[0].get("source_image", ""))
    ):
        analysis = record.get("analysis") or {}
        title = analysis.get("title") or record.get("title_from_filename", "")
        ident, domain, label = classify(title)
        img = record.get("source_image", "")
        report = record.get("report", "")
        rows = analysis.get("rows") or []
        cols = analysis.get("columns") or []
        sources.append(
            dict(
                report=report,
                page=record.get("page", ""),
                source_image=img,
                source_json=origin,
                title=title,
                indicator_id=ident,
                domain=domain,
                chart_type="table",
                analysis_status=record.get("status", ""),
                data_points=sum(len(r.get("cells") or {}) for r in rows),
                model_used=record.get("model_used", ""),
                model_confidence=analysis.get("confidence", ""),
                uncertainty_count=len(analysis.get("uncertainties") or []),
                cost_usd=(record.get("usage") or {}).get("cost", ""),
                source_type="table",
                table_type=analysis.get("table_type", ""),
            )
        )
        if record.get("status") != "success" or not isinstance(analysis, dict):
            issues.append(
                dict(
                    severity="high",
                    code="analysis_missing",
                    report=report,
                    indicator_id=ident,
                    source_image=img,
                    source_json=origin,
                    observation_id="",
                    detail="Table extraction not successful",
                )
            )
            continue
        row_lookup = {r.get("row_id"): r for r in rows}
        col_lookup = {c.get("column_id"): c for c in cols}
        for row in rows:
            rid = row.get("row_id", "")
            parent = row.get("parent_row_id") or ""
            path = []
            seen = set()
            q = row
            while q and q.get("row_id") not in seen:
                seen.add(q.get("row_id"))
                path.append(str(q.get("label") or ""))
                q = row_lookup.get(q.get("parent_row_id"))
            path = " > ".join(reversed(path))
            for col_id, cell in (row.get("cells") or {}).items():
                if not isinstance(cell, dict):
                    continue
                col = col_lookup.get(col_id)
                obs_id = f"table::{Path(img).stem}::{rid}::{col_id}"
                if col is None:
                    issues.append(
                        dict(
                            severity="medium",
                            code="unknown_column",
                            report=report,
                            indicator_id=ident,
                            source_image=img,
                            source_json=origin,
                            observation_id=obs_id,
                            detail=f"Unknown column {col_id}",
                        )
                    )
                    continue
                num = value_of(cell)
                year, basis = year_of(col, analysis, report_year, cols)
                kind = col.get("kind") or "value"
                unit = unit_of(col, analysis)
                if num is None:
                    missing.append(
                        dict(
                            report=report,
                            page=record.get("page", ""),
                            indicator_id=ident,
                            series=row.get("label", ""),
                            year=year or "",
                            source_image=img,
                            source_json=origin,
                            reason="missing_cell",
                            value_kind="table_cell",
                        )
                    )
                    continue
                role = row.get("role") or "component"
                section = row.get("section") or ""
                category = path
                # Reuse precisely matching existing figure indicators when semantically safe.
                point_ident, point_domain, point_label = ident, domain, label
                if ident == "electricity_sales_by_voltage" and kind in (
                    "year",
                    "value",
                ):
                    n = norm(row.get("label"))
                    if n in ("haute tension", "moyenne tension", "basse tension"):
                        suffix = {
                            "haute tension": "ht",
                            "moyenne tension": "mt",
                            "basse tension": "bt",
                        }[n]
                        point_ident = f"electricity_sales_{suffix}"
                        point_label = f"Ventes électricité {suffix.upper()}"
                if year is None:
                    issues.append(
                        dict(
                            severity="medium",
                            code="ambiguous_year",
                            report=report,
                            indicator_id=point_ident,
                            source_image=img,
                            source_json=origin,
                            observation_id=obs_id,
                            detail=basis,
                        )
                    )
                if basis == "report_year_fallback":
                    issues.append(
                        dict(
                            severity="low",
                            code="report_year_inferred",
                            report=report,
                            indicator_id=point_ident,
                            source_image=img,
                            source_json=origin,
                            observation_id=obs_id,
                            detail="Table has no explicit year; using year in report name",
                        )
                    )
                if not unit:
                    issues.append(
                        dict(
                            severity="medium",
                            code="unit_review",
                            report=report,
                            indicator_id=point_ident,
                            source_image=img,
                            source_json=origin,
                            observation_id=obs_id,
                            detail="No explicit table/column unit",
                        )
                    )
                notes = "Table extraction; hierarchy preserved; do not sum subtotal/total rows with components"
                raw.append(
                    dict(
                        observation_id=obs_id,
                        report=report,
                        report_year=report_year,
                        page=record.get("page", ""),
                        indicator_id=point_ident,
                        indicator_name=point_label,
                        domain=point_domain,
                        year=year if year is not None else "",
                        period_label=""
                        if kind in ("year", "value", "share")
                        else basis,
                        period_type="year"
                        if kind in ("year", "value", "share")
                        else kind,
                        category=category,
                        series_raw=row.get("label", ""),
                        value=fmt(num),
                        unit=unit,
                        value_original=fmt(num),
                        unit_original=col.get("unit")
                        or analysis.get("unit_context")
                        or "",
                        value_kind="table_cell",
                        conversion_factor="1",
                        index_base_year=col.get("base_year") or "",
                        source_image=img,
                        source_json=origin,
                        chart_type="table",
                        source_title=title,
                        validation_status="pending_review",
                        validation_notes=notes,
                        model_used=record.get("model_used", ""),
                        source_type="table",
                        table_type=analysis.get("table_type", ""),
                        section=section,
                        row_id=rid,
                        row_label=row.get("label", ""),
                        row_path=path,
                        parent_row_id=parent,
                        aggregation_role=role,
                        hierarchy_level=row.get("level", 0),
                        column_id=col_id,
                        column_label=col.get("label", ""),
                        column_kind=kind,
                        cell_status=cell.get("status", ""),
                        raw_cell=cell.get("raw", ""),
                        year_basis=basis,
                    )
                )
    return raw, sources, issues, missing


def table_master(rows):
    # No chart/table coalescing: distinct source observations remain traceable.
    out = []
    for r in rows:
        out.append(
            dict(
                observation_id=r["observation_id"],
                report=r["report"],
                indicator_id=r["indicator_id"],
                domain=r["domain"],
                year=r["year"],
                period_label=r["period_label"],
                period_type=r["period_type"],
                category=r["category"],
                value=r["value"],
                unit=r["unit"],
                index_base_year=r["index_base_year"],
                value_kind="table_cell",
                validation_status=r["validation_status"],
                source_count=1,
                source_images=r["source_image"],
                source_jsons=r["source_json"],
                source_type="table",
                table_type=r["table_type"],
                section=r["section"],
                row_id=r["row_id"],
                row_label=r["row_label"],
                row_path=r["row_path"],
                parent_row_id=r["parent_row_id"],
                aggregation_role=r["aggregation_role"],
                hierarchy_level=r["hierarchy_level"],
                column_id=r["column_id"],
                column_label=r["column_label"],
                column_kind=r["column_kind"],
                year_basis=r["year_basis"],
            )
        )
    return out


def import_tables(p):
    if p.is_file():
        paths = [p]
    elif p.is_dir():
        combined = p / "all_tables.json"
        paths = [combined] if combined.exists() else sorted(p.glob("*.json"))
    else:
        raise FileNotFoundError(p)
    found = {}
    for path in paths:
        docs = load_json(path)
        docs = docs if isinstance(docs, list) else [docs]
        for doc in docs:
            if (
                not isinstance(doc, dict)
                or not doc.get("source_image")
                or not str(doc.get("schema_version", "")).startswith(
                    "teip.table_vision"
                )
            ):
                continue
            key = (doc.get("report"), doc["source_image"])
            found[key] = (doc, str(path))
    return list(found.values())


def catalog_for(master):
    groups = collections.defaultdict(list)
    for r in master:
        groups[r["indicator_id"]].append(r)
    out = []
    for k, rr in sorted(groups.items()):
        years = sorted({int(r["year"]) for r in rr if str(r["year"]).isdigit()})
        out.append(
            dict(
                indicator_id=k,
                indicator_name=next(
                    (v["indicator_name"] for v in rr if v.get("indicator_name")), k
                ),
                domain=rr[0]["domain"],
                expected_unit="",
                observed_units=" | ".join(sorted({r["unit"] for r in rr if r["unit"]})),
                year_min=min(years) if years else "",
                year_max=max(years) if years else "",
                observation_count=len(rr),
                categories=len({r["category"] for r in rr}),
                validation_status="pending_review",
            )
        )
    return out


def main():
    p = argparse.ArgumentParser(
        description="Integrate TEIP table JSON into the existing chart CSV database (no API calls)"
    )
    p.add_argument("--report", required=True)
    p.add_argument("--root", default=str(DEFAULT_ROOT))
    p.add_argument("--tables", help="all_tables.json or individual table-JSON folder")
    p.add_argument("--figures", help="all_figures.json; optional")
    p.add_argument("--output", help="Output database folder")
    p.add_argument("--figures-converter", help="Path to existing json_to_csv.py")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-backup", action="store_true")
    args = p.parse_args()
    base = Path(args.root) / args.report
    table_path = (
        Path(args.tables)
        if args.tables
        else base / "tables" / "vlm_analysis" / "all_tables.json"
    )
    figure_path = (
        Path(args.figures)
        if args.figures
        else base / "figures_filtered" / "vlm_analysis" / "all_figures.json"
    )
    out = Path(args.output) if args.output else base / "database"
    report_match = re.search(r"(?:19|20)\d{2}", args.report)
    report_year = int(report_match.group()) if report_match else None
    try:
        records = import_tables(table_path)
        if not records:
            raise ValueError("No valid table records found")
        new_raw, new_src, new_issues, new_missing = extract_table(records, report_year)
        new_master = table_master(new_raw)
        # The old figure converter is reused unchanged and executed in a clean temporary directory.
        with tempfile.TemporaryDirectory(prefix="teip_csv_merge_") as temp:
            work = Path(temp)
            if figure_path.is_file():
                script = (
                    Path(args.figures_converter)
                    if args.figures_converter
                    else Path(__file__).parent / "json_to_csv.py"
                )
                if not script.is_file():
                    raise FileNotFoundError(f"Figure converter required: {script}")
                import importlib.util

                spec = importlib.util.spec_from_file_location(
                    "teip_figures_converter", script
                )
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                module.export(figure_path, [], work, report_year)
            elif out.is_dir():
                # Reuse only figure source rows, never imported table records.
                for rel in [
                    "master/raw_observations.csv",
                    "master/observations.csv",
                    "master/sources.csv",
                    "quality/validation_issues.csv",
                    "quality/missing_values.csv",
                    "quality/failed_analyses.csv",
                ]:
                    original = out / rel
                    if original.is_file():
                        rows = read_csv(original)
                        if rel.startswith("master/"):
                            rows = [
                                x
                                for x in rows
                                if x.get("source_type") != "table"
                                and x.get("chart_type") != "table"
                                and x.get("value_kind") != "table_cell"
                            ]
                        if rel.startswith("quality/"):
                            table_images = {r["source_image"] for r in new_src}
                            rows = [
                                x
                                for x in rows
                                if x.get("source_image") not in table_images
                            ]
                        write_csv(
                            work / rel,
                            list(rows[0].keys())
                            if rows
                            else {
                                "master/raw_observations.csv": RAW,
                                "master/observations.csv": MASTER,
                                "master/sources.csv": SRC,
                                "quality/validation_issues.csv": ISS,
                                "quality/missing_values.csv": MISS,
                                "quality/failed_analyses.csv": SRC,
                            }[rel],
                            rows,
                        )
            else:
                print(
                    "NOTE: no figure source or existing figure database found; importing tables only."
                )
            old_raw = read_csv(work / "master" / "raw_observations.csv")
            old_master = read_csv(work / "master" / "observations.csv")
            old_src = read_csv(work / "master" / "sources.csv")
            old_issues = read_csv(work / "quality" / "validation_issues.csv")
            old_missing = read_csv(work / "quality" / "missing_values.csv")
            for item in old_raw:
                item.setdefault("source_type", "figure")
                item["source_type"] = item.get("source_type") or "figure"
            for item in old_master:
                item.setdefault("source_type", "figure")
                item["source_type"] = item.get("source_type") or "figure"
            for item in old_src:
                item.setdefault("source_type", "figure")
                item["source_type"] = item.get("source_type") or "figure"
            # Protect manually corrected figure CSV observations when converter input is incomplete.
            bad_reports = {x["report"] for x in new_raw if x["report"] != args.report}
            if bad_reports:
                raise ValueError(
                    "Tables have unexpected report IDs: " + str(bad_reports)
                )
            raw = old_raw + new_raw
            master = old_master + new_master
            sources = old_src + new_src
            issues = old_issues + new_issues
            missing = old_missing + new_missing
            write_csv(work / "master" / "raw_observations.csv", RAW, raw)
            write_csv(work / "master" / "observations.csv", MASTER, master)
            write_csv(work / "master" / "sources.csv", SRC, sources)
            write_csv(work / "master" / "indicators.csv", CAT, catalog_for(raw))
            write_csv(work / "quality" / "validation_issues.csv", ISS, issues)
            write_csv(work / "quality" / "missing_values.csv", MISS, missing)
            write_csv(
                work / "quality" / "failed_analyses.csv",
                SRC,
                [s for s in sources if s.get("analysis_status") != "success"],
            )
            figure_issues = []
            for row in issues:
                key = (
                    row["report"],
                    row["source_image"],
                    row["indicator_id"],
                    row["severity"],
                    row["code"],
                )
                # Coalesce into per-source groups
                if not any(v["_key"] == key for v in figure_issues):
                    figure_issues.append(
                        dict(
                            _key=key,
                            report=row["report"],
                            source_image=row["source_image"],
                            indicator_id=row["indicator_id"],
                            severity=row["severity"],
                            code=row["code"],
                            detail=row["detail"],
                            affected_observations=0,
                        )
                    )
                if row.get("observation_id"):
                    next(v for v in figure_issues if v["_key"] == key)[
                        "affected_observations"
                    ] += 1
            pages = {(s["report"], s["source_image"]): s["page"] for s in sources}
            write_csv(
                work / "quality" / "figure_issues.csv",
                [
                    "report",
                    "page",
                    "indicator_id",
                    "source_image",
                    "severity",
                    "code",
                    "affected_observations",
                    "detail",
                ],
                [
                    dict(
                        page=pages.get((v["report"], v["source_image"]), ""),
                        **{k: vv for k, vv in v.items() if k != "_key"},
                    )
                    for v in figure_issues
                ],
            )
            by_id = collections.defaultdict(list)
            for r in master:
                by_id[(r["domain"], r["indicator_id"])].append(r)
            for (domain, ident), rr in by_id.items():
                write_csv(work / "datasets" / domain / (ident + ".csv"), MASTER, rr)
            # Maintain full cell-level audit independently of the master.
            write_csv(work / "tables" / "table_cells.csv", RAW, new_raw)
            write_csv(work / "tables" / "table_sources.csv", SRC, new_src)
            summary = {
                "report": args.report,
                "tables": len(records),
                "table_observations": len(new_master),
                "figure_observations": len(old_master),
                "combined_observations": len(master),
                "indicator_datasets": len(by_id),
                "issues": dict(collections.Counter(x["code"] for x in issues)),
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }
            (work / "quality" / "conversion_summary.json").write_text(
                json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf8"
            )
            print(json.dumps(summary, indent=2, ensure_ascii=False))
            if args.dry_run:
                print("DRY RUN: destination untouched:", out)
                return 0
            # Copy finished dataset and swap directories only after all processing succeeds.
            stage = out.with_name(out.name + "_teip_staging")
            if stage.exists():
                shutil.rmtree(stage)
            shutil.copytree(work, stage)
            backup = None
            if out.exists():
                backup = out.with_name(
                    "database_backup_" + datetime.now().strftime("%Y%m%d_%H%M%S")
                )
                if backup.exists():
                    raise FileExistsError(backup)
                out.rename(backup)
            try:
                stage.rename(out)
            except Exception:
                if backup is not None and backup.exists() and not out.exists():
                    backup.rename(out)
                raise
            if args.no_backup and backup is not None:
                shutil.rmtree(backup)
            print("Updated:", out)
            if backup and not args.no_backup:
                print("Backup:", backup)
            return 0
    except Exception as exc:
        print("ERROR:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
