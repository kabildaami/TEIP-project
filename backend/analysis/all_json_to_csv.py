#!/usr/bin/env python3
"""Build one provenance-preserving CSV database from TEIP figure/table JSON.

The script uses only the Python standard library. It scans all annual-report
folders below ``--root`` for ``all_figures*.json`` and ``all_tables*.json``.
The JSON files remain the immutable extraction archive; this script creates a
combined, long-format database and model-facing CSV views.

Run from the project root:
    python -m backend.analysis.all_json_to_csv

Test or use another corpus:
    python -m backend.analysis.all_json_to_csv --root ./reports_parsed --output ./database
    python -m backend.analysis.all_json_to_csv --input-dir ./json_exports --output ./database
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from backend.config import PARSED as DEFAULT_PARSED

DEFAULT_ROOT = DEFAULT_PARSED
DEFAULT_OUTPUT = DEFAULT_ROOT / "database"

SOURCE_FIELDS = [
    "source_id",
    "source_type",
    "report",
    "report_year",
    "page",
    "title",
    "source_image",
    "source_image_path",
    "source_json",
    "image_sha256",
    "schema_version",
    "analysis_status",
    "model_requested",
    "model_used",
    "analyzed_at",
    "duration_seconds",
    "cost_usd",
    "confidence",
    "uncertainty_count",
    "extracted_item_count",
    "validation_errors_json",
    "record_error",
    "indicator_id",
    "domain",
]
OBSERVATION_FIELDS = [
    "observation_id",
    "source_id",
    "source_type",
    "report",
    "report_year",
    "page",
    "indicator_id",
    "indicator_name",
    "domain",
    "measure",
    "year",
    "period_start",
    "period_end",
    "period_label",
    "period_type",
    "series",
    "category",
    "value",
    "unit",
    "value_original",
    "unit_original",
    "value_kind",
    "evidence_notes",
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
    "index_base_year",
    "chart_type",
    "source_title",
    "source_image",
    "source_json",
    "validation_status",
    "validation_notes",
    "model_used",
]
FIGURE_FIELDS = [
    "source_id",
    "report",
    "page",
    "title",
    "chart_type",
    "language",
    "description",
    "subject",
    "time_period_json",
    "units_json",
    "x_axis_json",
    "y_axis_json",
    "legend_json",
    "visible_text_json",
    "trends_json",
    "key_observations_json",
    "comparisons_json",
    "uncertainties_json",
    "data_extraction_feasibility",
    "confidence",
    "source_image",
    "source_json",
]
TABLE_ROW_FIELDS = [
    "source_id",
    "report",
    "page",
    "table_type",
    "row_id",
    "row_label",
    "parent_row_id",
    "hierarchy_level",
    "aggregation_role",
    "section",
    "row_path",
    "source_image",
    "source_json",
]
TABLE_COLUMN_FIELDS = [
    "source_id",
    "report",
    "page",
    "table_type",
    "column_id",
    "column_label",
    "column_kind",
    "year",
    "unit",
    "base_year",
    "period_start",
    "period_end",
    "year_basis",
    "source_image",
    "source_json",
]
TABLE_METADATA_FIELDS = [
    "source_id",
    "report",
    "page",
    "title",
    "table_type",
    "unit_context",
    "language",
    "year_context",
    "footnotes_json",
    "uncertainties_json",
    "confidence",
    "source_image",
    "source_json",
]
TABLE_CELL_FIELDS = [
    "source_id",
    "report",
    "page",
    "table_type",
    "row_id",
    "row_label",
    "row_path",
    "parent_row_id",
    "hierarchy_level",
    "aggregation_role",
    "section",
    "column_id",
    "column_label",
    "column_kind",
    "year",
    "unit",
    "base_year",
    "raw_value",
    "numeric_value",
    "cell_status",
    "cell_note",
    "source_image",
    "source_json",
]
ISSUE_FIELDS = [
    "severity",
    "code",
    "source_id",
    "source_type",
    "report",
    "page",
    "indicator_id",
    "source_image",
    "source_json",
    "observation_id",
    "detail",
]
INDICATOR_FIELDS = [
    "indicator_id",
    "indicator_name",
    "domain",
    "expected_unit",
    "observed_units",
    "report_count",
    "year_min",
    "year_max",
    "observation_count",
    "source_count",
    "mapping_status",
]


# Ordered, broad semantic aliases shared by figure and table extraction.
# Add aliases here as new terminology appears. Unmatched records are retained
# under an ``unmapped_...`` ID and surfaced in validation_issues.csv.
INDICATOR_RULES: list[tuple[str, str, str, str, str]] = [
    (
        r"bilan national electricite|bilan electricite|bilan energie electrique|bilan de l energie emise|energie emise et distribuee|energie injectee",
        "electricity_balance",
        "electricity",
        "Electricity balance",
        "GWh",
    ),
    (
        r"bilan national gaz|bilan gaz|prelevements globaux|disponibilites totales de gaz",
        "gas_balance",
        "gas",
        "Gas balance",
        "",
    ),
    (
        r"bilan national de l energie primaire|bilan energie primaire",
        "primary_energy_balance",
        "energy",
        "Primary energy balance",
        "",
    ),
    (
        r"puissance installee|puissances installees|installed capacity",
        "installed_capacity",
        "electricity",
        "Installed capacity",
        "MW",
    ),
    (
        r"production.*(electricite|equipement|combustible|source)|repartition de la production|la production de l electricite",
        "electricity_generation",
        "electricity",
        "Electricity generation",
        "GWh",
    ),
    (
        r"mix electrique|repartition.*production.*equipement",
        "electricity_mix",
        "electricity",
        "Electricity generation mix",
        "%",
    ),
    (
        r"puissance maximale de pointe|evolution de la pointe|courbes? des? charges?|diagramme de charge|charge de pointe|pointe de la demande|journee.*puissance maximale",
        "electricity_peak_demand",
        "electricity",
        "Electricity peak demand",
        "MW",
    ),
    (
        r"ventes.*(electricite.*)?haute tension|haute tension.*ventes|ventes ht|evolution de la haute tension par annee",
        "electricity_sales_ht",
        "electricity",
        "Electricity sales, high voltage",
        "GWh",
    ),
    (
        r"ventes.*(electricite.*)?moyenne tension|moyenne tension.*ventes|ventes mt|^moyenne tension$",
        "electricity_sales_mt",
        "electricity",
        "Electricity sales, medium voltage",
        "GWh",
    ),
    (
        r"ventes.*(electricite.*)?basse tension|basse tension.*ventes|ventes bt",
        "electricity_sales_bt",
        "electricity",
        "Electricity sales, low voltage",
        "GWh",
    ),
    (
        r"ventes.*electricite|electricity sales",
        "electricity_sales",
        "electricity",
        "Electricity sales",
        "GWh",
    ),
    (
        r"nombre de clients?.*(electricite|basse tension)|clients?.*(electricite|basse tension)|branchements.*electricite",
        "electricity_customers",
        "electricity",
        "Electricity customers",
        "customers",
    ),
    (
        r"repartition.*electricite.*(secteur|region)|energie electrique consommee par region|distribution de l electricite",
        "electricity_distribution",
        "electricity",
        "Electricity distribution",
        "GWh",
    ),
    (
        r"electrification",
        "electrification_rate",
        "electricity",
        "Electrification rate",
        "%",
    ),
    (
        r"consommation.*combustible|combustible.*production",
        "power_plant_fuel_consumption",
        "energy",
        "Power plant fuel consumption",
        "",
    ),
    (
        r"consommation specifique|consommation.*gaz|consommation des clients.*pression|utilisations? du gaz|utilisation du gaz|gaz par secteur|consommation nationale.*propane",
        "gas_consumption",
        "gas",
        "Gas consumption",
        "",
    ),
    (
        r"ventes.*gaz|gaz.*ventes|utilisation.*gaz|ventes.*basse pression",
        "gas_sales_or_use",
        "gas",
        "Gas sales or use",
        "",
    ),
    (
        r"nombre de clients gaz|clients gaz|clients.*basse pression",
        "gas_customers",
        "gas",
        "Gas customers",
        "customers",
    ),
    (
        r"production gaz|gaz el borma|gaz et condensat",
        "natural_gas_production",
        "gas",
        "Natural gas production",
        "",
    ),
    (
        r"approvisionnement.*gaz|quantites.*gaz.*disposition|achats gaz|prelevements.*gaz|disponibilites.*(gaz|gpl|produits g p l)|le gaz$",
        "gas_supply",
        "gas",
        "Gas supply",
        "",
    ),
    (
        r"production.*(gpl|usine g p l)|usine g p l",
        "gpl_production",
        "gas",
        "LPG production",
        "",
    ),
    (
        r"reseau.*gaz|reseaux gaz|longueur.*gaz",
        "gas_network_length",
        "infrastructure",
        "Gas network length",
        "km",
    ),
    (
        r"reseau.*transport|reseau.*distribution|transport de l electricite|pertes sur le reseau|assainissement du reseau",
        "electricity_network",
        "infrastructure",
        "Electricity network",
        "",
    ),
    (
        r"drr|dd aux|dd ?/|dd.*100 ?km|taux de frequence|taux de gravite|defauts.*reseau|indicateurs d exploitation technique|qualite de service|energie non distribuee",
        "network_reliability",
        "infrastructure",
        "Network reliability",
        "",
    ),
    (
        r"nombre de branchements",
        "network_connections",
        "infrastructure",
        "Network connections",
        "",
    ),
    (
        r"^evolution du nombre de clients?$|^nombre de clients?$",
        "customer_count",
        "energy",
        "Energy customers",
        "customers",
    ),
    (
        r"effectif|effectifs|mouvement des effectifs|structure des effectifs",
        "workforce",
        "human_resources",
        "Workforce",
        "employees",
    ),
    (
        r"remuneration|formation",
        "workforce_conditions",
        "human_resources",
        "Workforce conditions",
        "",
    ),
    (r"investissement", "investment", "finance", "Investment", "MDT"),
    (
        r"chiffre d affaires?|chiffres d affaires|revenus|ventilation des revenus|structure du chiffre d affaire",
        "revenue",
        "finance",
        "Revenue",
        "MDT",
    ),
    (r"^ventes$", "sales", "energy", "Energy sales", ""),
    (
        r"bilan au 31|bilan comptable|etat de resultat|flux de tresorerie|cout des ventes",
        "financial_statements",
        "finance",
        "Financial statements",
        "",
    ),
    (
        r"indice.*prix|indices de prix|prix de vente",
        "price_indices",
        "prices",
        "Price indices",
        "index",
    ),
]


def norm(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", text)).strip()


def slug(value: Any, max_len: int = 64) -> str:
    return (
        re.sub(r"[^a-z0-9]+", "_", norm(value)).strip("_")[:max_len].strip("_")
        or "unknown"
    )


def json_cell(value: Any) -> str:
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        if value is not None
        else ""
    )


def number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("\u202f", "").replace("\xa0", "").replace(" ", "")
    if not text:
        return None
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    # A comma is treated as a decimal separator only when JSON did not already
    # supply a numeric value. The raw text is always retained for review.
    if "," in text and "." not in text:
        text = text.replace(",", ".")
    elif "," in text and "." in text:
        text = text.replace(",", "")
    text = re.sub(r"(?<=\d)%$", "", text)
    try:
        return float(text)
    except ValueError:
        return None


def fmt(value: Any) -> str:
    n = number(value)
    if n is None:
        return ""
    return f"{n:.12f}".rstrip("0").rstrip(".") if n else "0"


def year_from_report(report: str) -> int | None:
    # These report IDs contain the publication year, e.g. ..._2015_fr.
    match = re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", str(report or ""))
    return int(match.group()) if match else None


def classify(title: str) -> tuple[str, str, str, str, bool]:
    n = norm(title)
    for pattern, ident, domain, name, unit in INDICATOR_RULES:
        if re.search(pattern, n):
            return ident, domain, name, unit, True
    return (
        "unmapped_" + slug(title),
        "unmapped",
        str(title or "Unmapped indicator"),
        "",
        False,
    )


def csv_write(path: Path, fields: list[str], rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def source_id(record: dict[str, Any], source_type: str) -> str:
    key = "|".join(
        (
            str(record.get("report", "")),
            source_type,
            str(record.get("source_image", "")),
        )
    )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]


def discover_files(root: Path, input_dir: Path | None, output: Path) -> list[Path]:
    base = input_dir or root
    if not base.exists():
        raise FileNotFoundError(f"Input directory does not exist: {base}")
    out_abs = output.resolve(strict=False)
    found = []
    for path in base.rglob("*.json"):
        if (
            out_abs == path.resolve(strict=False)
            or out_abs in path.resolve(strict=False).parents
        ):
            continue
        if re.fullmatch(
            r"all_(?:figures|tables)(?:\(\d+\))?\.json", path.name, flags=re.I
        ):
            found.append(path)
    return sorted(found)


def load_records(
    paths: list[Path], source_base: Path
) -> tuple[list[tuple[dict[str, Any], Path, str]], list[dict[str, Any]]]:
    """Read all combined exports; deduplicate report/image by newest success."""
    selected: dict[tuple[str, str, str], tuple[dict[str, Any], Path, str]] = {}
    issues: list[dict[str, Any]] = []
    resolved_base = source_base.resolve(strict=False)
    for path in paths:
        try:
            origin = path.resolve(strict=False).relative_to(resolved_base)
        except ValueError:
            origin = path
        try:
            payload = read_json(path)
        except Exception as exc:
            issues.append(
                {
                    "severity": "high",
                    "code": "json_read_error",
                    "source_json": str(origin),
                    "detail": str(exc),
                }
            )
            continue
        docs = payload if isinstance(payload, list) else [payload]
        for record in docs:
            if not isinstance(record, dict) or not record.get("source_image"):
                continue
            schema = str(record.get("schema_version", ""))
            if schema.startswith("teip.table"):
                source_type = "table"
            elif schema.startswith("teip.chart") or isinstance(
                record.get("analysis"), dict
            ):
                source_type = "figure"
            else:
                continue
            key = (
                str(record.get("report", "")),
                source_type,
                str(record["source_image"]),
            )
            previous = selected.get(key)
            if previous is None:
                selected[key] = (record, origin, source_type)
                continue
            old = previous[0]
            rank = (
                record.get("status") == "success",
                str(record.get("analyzed_at", "")),
            )
            old_rank = (old.get("status") == "success", str(old.get("analyzed_at", "")))
            if rank > old_rank:
                selected[key] = (record, origin, source_type)
            issues.append(
                {
                    "severity": "low",
                    "code": "duplicate_source_record",
                    "source_type": source_type,
                    "report": record.get("report", ""),
                    "source_image": record.get("source_image", ""),
                    "source_json": str(origin),
                    "detail": "Duplicate report/image record encountered; best successful/latest record retained.",
                }
            )
    records = sorted(
        selected.values(),
        key=lambda x: (
            str(x[0].get("report", "")),
            x[2],
            int(x[0].get("page") or 0),
            str(x[0].get("source_image", "")),
        ),
    )
    return records, issues


def source_row(
    record: dict[str, Any], path: Path, source_type: str
) -> tuple[dict[str, Any], tuple[str, str, str, str, bool]]:
    analysis = (
        record.get("analysis") if isinstance(record.get("analysis"), dict) else {}
    )
    title = str(
        analysis.get("title")
        or record.get("title_from_filename")
        or record.get("source_image", "")
    )
    indicator = classify(title)
    if source_type == "table":
        item_count = sum(
            len(row.get("cells") or {})
            for row in analysis.get("rows") or []
            if isinstance(row, dict)
        )
        confidence = analysis.get("confidence", "")
        uncertainties = analysis.get("uncertainties") or []
    else:
        item_count = len(analysis.get("data_points") or [])
        confidence = analysis.get("confidence", "")
        uncertainties = analysis.get("uncertainties") or []
    usage = record.get("usage") if isinstance(record.get("usage"), dict) else {}
    row = {
        "source_id": source_id(record, source_type),
        "source_type": source_type,
        "report": record.get("report", ""),
        "report_year": year_from_report(str(record.get("report", ""))) or "",
        "page": record.get("page", ""),
        "title": title,
        "source_image": record.get("source_image", ""),
        "source_image_path": record.get("source_image_path", ""),
        "source_json": str(path),
        "image_sha256": record.get("image_sha256", ""),
        "schema_version": record.get("schema_version", ""),
        "analysis_status": record.get("status", "unknown"),
        "model_requested": record.get("model_requested", ""),
        "model_used": record.get("model_used", ""),
        "analyzed_at": record.get("analyzed_at", ""),
        "duration_seconds": record.get("duration_seconds", ""),
        "cost_usd": usage.get("cost", ""),
        "confidence": confidence,
        "uncertainty_count": len(uncertainties),
        "extracted_item_count": item_count,
        "validation_errors_json": json_cell(record.get("validation_errors")),
        "record_error": record.get("error", ""),
        "indicator_id": indicator[0],
        "domain": indicator[1],
    }
    return row, indicator


def issue(
    severity: str, code: str, source: dict[str, Any], detail: str, obs_id: str = ""
) -> dict[str, Any]:
    return {
        "severity": severity,
        "code": code,
        "source_id": source.get("source_id", ""),
        "source_type": source.get("source_type", ""),
        "report": source.get("report", ""),
        "page": source.get("page", ""),
        "indicator_id": source.get("indicator_id", ""),
        "source_image": source.get("source_image", ""),
        "source_json": source.get("source_json", ""),
        "observation_id": obs_id,
        "detail": detail,
    }


def row_path(row: dict[str, Any], lookup: dict[str, dict[str, Any]]) -> str:
    labels: list[str] = []
    seen: set[str] = set()
    current: dict[str, Any] | None = row
    while current:
        rid = str(current.get("row_id", ""))
        if rid in seen:
            break
        seen.add(rid)
        label = str(current.get("label") or "").strip()
        if label:
            labels.append(label)
        parent = str(current.get("parent_row_id") or "")
        current = lookup.get(parent)
    return " > ".join(reversed(labels))


def base_observation(
    source: dict[str, Any], indicator: tuple[str, str, str, str, bool], obs_id: str
) -> dict[str, Any]:
    ident, domain, name, _, mapped = indicator
    return {
        "observation_id": obs_id,
        "source_id": source["source_id"],
        "source_type": source["source_type"],
        "report": source["report"],
        "report_year": source["report_year"],
        "page": source["page"],
        "indicator_id": ident,
        "indicator_name": name,
        "domain": domain,
        "validation_status": "pending_review" if mapped else "needs_mapping",
        "model_used": source["model_used"],
        "source_title": source["title"],
        "source_image": source["source_image"],
        "source_json": source["source_json"],
    }


def extract_figure(
    record: dict[str, Any],
    source: dict[str, Any],
    indicator: tuple[str, str, str, str, bool],
) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
    analysis = (
        record.get("analysis") if isinstance(record.get("analysis"), dict) else {}
    )
    observations: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    chart_type = analysis.get("figure_type", "")
    points = analysis.get("data_points") or []
    # Keep explicitly labelled values when a model supplied no point list.
    if not points and analysis.get("visible_values"):
        points = [
            {
                "series": x.get("series"),
                "category_or_time": x.get("category"),
                "value": x.get("value"),
                "unit": x.get("unit"),
                "value_kind": "explicit_label",
                "notes": x.get("evidence"),
            }
            for x in analysis.get("visible_values", [])
            if isinstance(x, dict)
        ]
    if record.get("status") != "success":
        issues.append(
            issue(
                "high",
                "analysis_failed",
                source,
                str(record.get("error") or "Figure analysis did not succeed."),
            )
        )
    if not indicator[4]:
        issues.append(
            issue(
                "medium",
                "unmapped_indicator",
                source,
                "Review title and chart labels; observation is retained under an unmapped indicator ID.",
            )
        )
    if analysis.get("uncertainties"):
        issues.append(
            issue(
                "medium",
                "model_uncertainty",
                source,
                json_cell(analysis.get("uncertainties")),
            )
        )
    if not points:
        issues.append(
            issue(
                "medium",
                "no_data_points",
                source,
                "No numeric or explicitly labelled values were extracted.",
            )
        )
    for index, point in enumerate(points, 1):
        if not isinstance(point, dict):
            continue
        value = number(point.get("value"))
        obs_id = f"{source['source_id']}:fig:{index:04d}"
        if value is None:
            issues.append(
                issue(
                    "medium",
                    "invalid_or_missing_figure_value",
                    source,
                    f"Data point {index}: value {point.get('value')!r} is not numeric.",
                    obs_id,
                )
            )
            continue
        obs = base_observation(source, indicator, obs_id)
        raw_series = str(point.get("series") or "").strip()
        raw_label = str(point.get("category_or_time") or "").strip()
        year = None
        if re.fullmatch(r"(?:19|20)\d{2}", raw_label):
            year = int(raw_label)
            period_type = "year"
            period_label = ""
            category = ""
        elif re.fullmatch(r"(?:19|20)\d{2}", raw_series):
            year = int(raw_series)
            period_type = "year"
            period_label = ""
            category = raw_label
            raw_series = raw_label
        elif raw_label:
            period_type = "category"
            period_label = raw_label
            category = raw_label
        else:
            period_type = "snapshot"
            period_label = ""
            category = raw_series
        unit = str(point.get("unit") or "").strip()
        expected = indicator[3]
        if not unit and expected and expected != "index":
            unit = ""
        elif unit:
            unit = normalize_unit(unit)
        if not unit:
            issues.append(
                issue(
                    "low",
                    "unit_not_explicit",
                    source,
                    f"Point {index} has no explicit unit; expected unit is {expected or 'unknown'}, not imputed.",
                    obs_id,
                )
            )
        notes = point.get("notes")
        obs.update(
            {
                "measure": indicator[2] + "." + indicator[0],
                "year": year if year is not None else "",
                "period_start": year if year is not None else "",
                "period_end": year if year is not None else "",
                "period_label": period_label,
                "period_type": period_type,
                "series": raw_series,
                "category": category,
                "value": fmt(value),
                "unit": unit,
                "value_original": fmt(value),
                "unit_original": point.get("unit", ""),
                "value_kind": point.get("value_kind", "unspecified"),
                "evidence_notes": notes or "",
                "chart_type": chart_type,
            }
        )
        observations.append(obs)
    figure_metadata = {
        "source_id": source["source_id"],
        "report": source["report"],
        "page": source["page"],
        "title": source["title"],
        "chart_type": chart_type,
        "language": analysis.get("language", ""),
        "description": analysis.get("description", ""),
        "subject": analysis.get("subject", ""),
        "time_period_json": json_cell(analysis.get("time_period")),
        "units_json": json_cell(analysis.get("units")),
        "x_axis_json": json_cell(analysis.get("x_axis")),
        "y_axis_json": json_cell(analysis.get("y_axis")),
        "legend_json": json_cell(analysis.get("legend")),
        "visible_text_json": json_cell(analysis.get("visible_text")),
        "trends_json": json_cell(analysis.get("trends")),
        "key_observations_json": json_cell(analysis.get("key_observations")),
        "comparisons_json": json_cell(analysis.get("comparisons")),
        "uncertainties_json": json_cell(analysis.get("uncertainties")),
        "data_extraction_feasibility": analysis.get("data_extraction_feasibility", ""),
        "confidence": analysis.get("confidence", ""),
        "source_image": source["source_image"],
        "source_json": source["source_json"],
    }
    return observations, figure_metadata, issues


def normalize_unit(unit: Any) -> str:
    text = str(unit or "").strip()
    mapping = {
        "gwh": "GWh",
        "mwh": "MWh",
        "kwh": "kWh",
        "mw": "MW",
        "kw": "kW",
        "ktep": "ktep",
        "k tep": "ktep",
        "ktm": "kTM",
        "mdt": "MDT",
        "dt": "DT",
        "km": "km",
        "%": "%",
        "clients": "customers",
        "personnes": "employees",
    }
    return mapping.get(norm(text), text)


def year_for_column(
    column: dict[str, Any],
    analysis: dict[str, Any],
    report_year: int | None,
    columns: list[dict[str, Any]],
    row: dict[str, Any] | None = None,
) -> tuple[int | None, str, int | None, int | None]:
    if column.get("year") is not None:
        y = int(column["year"])
        return y, "explicit_column_year", y, y
    match = re.search(r"(?:19|20)\d{2}", str(column.get("column_id", "")))
    if match:
        y = int(match.group())
        return y, "column_id_year", y, y
    kind = str(column.get("kind") or "value").lower()
    explicit_years = sorted(
        {
            int(c["year"])
            for c in columns
            if isinstance(c, dict)
            and c.get("year") is not None
            and str(c.get("kind") or "value") in ("year", "value")
        }
    )
    # A number of operational tables put time in rows (for example, "En 2008")
    # and put measures in the columns. Preserve that axis before falling back.
    if row:
        row_text = " ".join((str(row.get("label") or ""), str(row.get("row_id") or "")))
        row_year = re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", row_text)
        if row_year:
            y = int(row_year.group())
            return y, "row_label_year", y, y
    if kind in ("absolute_variation", "percentage_variation", "variation", "change"):
        if len(explicit_years) >= 2:
            return (
                None,
                f"change_between_{explicit_years[-2]}_{explicit_years[-1]}",
                explicit_years[-2],
                explicit_years[-1],
            )
        return None, "change_period_ambiguous", None, None
    if kind in ("share", "percentage_share"):
        if len(explicit_years) == 1:
            y = explicit_years[0]
            return y, "share_associated_with_single_year", y, y
        return None, "share_year_ambiguous", None, None
    if analysis.get("year_context") is not None:
        y = int(analysis["year_context"])
        return y, "explicit_table_year_context", y, y
    if len(explicit_years) == 1:
        y = explicit_years[0]
        return y, "single_explicit_table_year", y, y
    table_type = str(analysis.get("table_type") or "")
    if report_year and table_type in {
        "energy_balance",
        "category_breakdown",
        "operational_indicators",
        "financial_statement",
    }:
        return report_year, "report_year_snapshot_fallback", report_year, report_year
    return None, "year_unknown_or_ambiguous", None, None


def extract_table(
    record: dict[str, Any],
    source: dict[str, Any],
    indicator: tuple[str, str, str, str, bool],
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, Any],
]:
    analysis = (
        record.get("analysis") if isinstance(record.get("analysis"), dict) else {}
    )
    rows = analysis.get("rows") or []
    columns = analysis.get("columns") or []
    row_lookup = {str(r.get("row_id", "")): r for r in rows if isinstance(r, dict)}
    column_lookup = {
        str(c.get("column_id", "")): c for c in columns if isinstance(c, dict)
    }
    observations: list[dict[str, Any]] = []
    row_records: list[dict[str, Any]] = []
    column_records: list[dict[str, Any]] = []
    cell_records: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    table_metadata = {
        "source_id": source["source_id"],
        "report": source["report"],
        "page": source["page"],
        "title": source["title"],
        "table_type": analysis.get("table_type", ""),
        "unit_context": analysis.get("unit_context", ""),
        "language": analysis.get("language", ""),
        "year_context": analysis.get("year_context", ""),
        "footnotes_json": json_cell(analysis.get("footnotes")),
        "uncertainties_json": json_cell(analysis.get("uncertainties")),
        "confidence": analysis.get("confidence", ""),
        "source_image": source["source_image"],
        "source_json": source["source_json"],
    }
    if record.get("status") != "success":
        issues.append(
            issue(
                "high",
                "analysis_failed",
                source,
                str(record.get("error") or "Table analysis did not succeed."),
            )
        )
    if not indicator[4]:
        issues.append(
            issue(
                "medium",
                "unmapped_indicator",
                source,
                "Review table title and row/column labels; cells are retained under an unmapped indicator ID.",
            )
        )
    for column in columns:
        if not isinstance(column, dict):
            continue
        year, basis, period_start, period_end = year_for_column(
            column, analysis, year_from_report(str(record.get("report", ""))), columns
        )
        column_records.append(
            {
                "source_id": source["source_id"],
                "report": source["report"],
                "page": source["page"],
                "table_type": analysis.get("table_type", ""),
                "column_id": column.get("column_id", ""),
                "column_label": column.get("label", ""),
                "column_kind": column.get("kind", ""),
                "year": year if year is not None else "",
                "unit": normalize_unit(
                    column.get("unit") or analysis.get("unit_context", "")
                ),
                "base_year": column.get("base_year", ""),
                "period_start": period_start or "",
                "period_end": period_end or "",
                "year_basis": basis,
                "source_image": source["source_image"],
                "source_json": source["source_json"],
            }
        )
    for row in rows:
        if not isinstance(row, dict):
            continue
        rid = str(row.get("row_id", ""))
        path = row_path(row, row_lookup)
        role = row.get("role", "")
        row_records.append(
            {
                "source_id": source["source_id"],
                "report": source["report"],
                "page": source["page"],
                "table_type": analysis.get("table_type", ""),
                "row_id": rid,
                "row_label": row.get("label", ""),
                "parent_row_id": row.get("parent_row_id", ""),
                "hierarchy_level": row.get("level", ""),
                "aggregation_role": role,
                "section": row.get("section", ""),
                "row_path": path,
                "source_image": source["source_image"],
                "source_json": source["source_json"],
            }
        )
        for col_id, cell in (row.get("cells") or {}).items():
            if not isinstance(cell, dict):
                cell = {"raw": cell, "value": cell, "status": "unknown", "note": ""}
            column = column_lookup.get(str(col_id))
            if column is None:
                issues.append(
                    issue(
                        "medium",
                        "unknown_table_column",
                        source,
                        f"Row {rid} references column {col_id!r} which is absent from columns.",
                    )
                )
                continue
            year, year_basis, period_start, period_end = year_for_column(
                column,
                analysis,
                year_from_report(str(record.get("report", ""))),
                columns,
                row,
            )
            value = number(cell.get("value"))
            raw = cell.get("raw")
            status = str(
                cell.get("status") or ("observed" if value is not None else "blank")
            )
            unit = normalize_unit(
                column.get("unit") or analysis.get("unit_context", "")
            )
            cell_row = {
                "source_id": source["source_id"],
                "report": source["report"],
                "page": source["page"],
                "table_type": analysis.get("table_type", ""),
                "row_id": rid,
                "row_label": row.get("label", ""),
                "row_path": path,
                "parent_row_id": row.get("parent_row_id", ""),
                "hierarchy_level": row.get("level", ""),
                "aggregation_role": role,
                "section": row.get("section", ""),
                "column_id": col_id,
                "column_label": column.get("label", ""),
                "column_kind": column.get("kind", ""),
                "year": year if year is not None else "",
                "unit": unit,
                "base_year": column.get("base_year", ""),
                "period_start": period_start if period_start is not None else "",
                "period_end": period_end if period_end is not None else "",
                "year_basis": year_basis,
                "raw_value": raw if raw is not None else "",
                "numeric_value": fmt(value),
                "cell_status": status,
                "cell_note": cell.get("note") or "",
                "source_image": source["source_image"],
                "source_json": source["source_json"],
            }
            cell_records.append(cell_row)
            obs_id = f"{source['source_id']}:table:{slug(rid, 32)}:{slug(col_id, 32)}"
            if value is None:
                issues.append(
                    issue(
                        "low",
                        "non_numeric_table_cell",
                        source,
                        f"{path} / {column.get('label', col_id)}: status={status}; raw={raw!r}.",
                        obs_id,
                    )
                )
                continue
            obs = base_observation(source, indicator, obs_id)
            obs.update(
                {
                    "measure": indicator[2] + "." + indicator[0],
                    "year": year if year is not None else "",
                    "period_start": period_start if period_start is not None else "",
                    "period_end": period_end if period_end is not None else "",
                    "period_label": ""
                    if year is not None
                    else str(column.get("label") or year_basis),
                    "period_type": "year"
                    if year is not None
                    else str(column.get("kind") or "unknown"),
                    "series": row.get("label", ""),
                    "category": path,
                    "value": fmt(value),
                    "unit": unit,
                    "value_original": raw if raw is not None else fmt(value),
                    "unit_original": column.get("unit")
                    or analysis.get("unit_context", ""),
                    "value_kind": "table_cell",
                    "evidence_notes": cell.get("note") or "",
                    "table_type": analysis.get("table_type", ""),
                    "section": row.get("section", ""),
                    "row_id": rid,
                    "row_label": row.get("label", ""),
                    "row_path": path,
                    "parent_row_id": row.get("parent_row_id", ""),
                    "aggregation_role": role,
                    "hierarchy_level": row.get("level", ""),
                    "column_id": col_id,
                    "column_label": column.get("label", ""),
                    "column_kind": column.get("kind", ""),
                    "cell_status": status,
                    "raw_cell": raw if raw is not None else "",
                    "year_basis": year_basis,
                    "index_base_year": column.get("base_year", ""),
                    "chart_type": "table",
                }
            )
            observations.append(obs)
            if year_basis == "report_year_snapshot_fallback":
                issues.append(
                    issue(
                        "low",
                        "report_year_inferred",
                        source,
                        "Table cell uses report year because the source column has no year.",
                        obs_id,
                    )
                )
            elif year_basis in {
                "year_unknown_or_ambiguous",
                "change_period_ambiguous",
                "share_year_ambiguous",
            }:
                issues.append(
                    issue(
                        "medium",
                        "period_ambiguous",
                        source,
                        f"Could not assign a precise period: {year_basis}.",
                        obs_id,
                    )
                )
            if not unit:
                issues.append(
                    issue(
                        "low",
                        "unit_missing",
                        source,
                        "No explicit table or column unit.",
                        obs_id,
                    )
                )
    if analysis.get("uncertainties"):
        issues.append(
            issue(
                "medium",
                "model_uncertainty",
                source,
                json_cell(analysis.get("uncertainties")),
            )
        )
    return (
        observations,
        row_records,
        column_records,
        cell_records,
        issues,
        table_metadata,
    )


def make_indicators(
    observations: list[dict[str, Any]], sources: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    src_by_indicator: dict[str, set[str]] = defaultdict(set)
    for row in observations:
        groups[row["indicator_id"]].append(row)
        src_by_indicator[row["indicator_id"]].add(row["source_id"])
    src_map = {s["source_id"]: s for s in sources}
    out = []
    for ident, rows in sorted(groups.items()):
        years = sorted(
            {int(r["year"]) for r in rows if str(r.get("year", "")).isdigit()}
        )
        source_rows = [src_map[s] for s in src_by_indicator[ident] if s in src_map]
        units = sorted({str(r["unit"]) for r in rows if r.get("unit")})
        mapped = all(r.get("domain") != "unmapped" for r in rows)
        out.append(
            {
                "indicator_id": ident,
                "indicator_name": rows[0]["indicator_name"],
                "domain": rows[0]["domain"],
                "expected_unit": next(
                    (x[4] for x in INDICATOR_RULES if x[1] == ident), ""
                ),
                "observed_units": " | ".join(units),
                "report_count": len({r["report"] for r in rows}),
                "year_min": min(years) if years else "",
                "year_max": max(years) if years else "",
                "observation_count": len(rows),
                "source_count": len(source_rows),
                "mapping_status": "mapped" if mapped else "needs_review",
            }
        )
    return out


def write_database(
    records: list[tuple[dict[str, Any], Path, str]],
    output: Path,
    dry_run: bool = False,
    loader_issues: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    sources: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []
    figures: list[dict[str, Any]] = []
    table_rows: list[dict[str, Any]] = []
    table_columns: list[dict[str, Any]] = []
    table_cells: list[dict[str, Any]] = []
    table_metadata: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = list(loader_issues or [])
    for record, origin, source_type in records:
        src, indicator = source_row(record, origin, source_type)
        sources.append(src)
        if source_type == "figure":
            obs, metadata, source_issues = extract_figure(record, src, indicator)
            observations.extend(obs)
            figures.append(metadata)
            issues.extend(source_issues)
        else:
            obs, row_data, column_data, cell_data, source_issues, metadata = (
                extract_table(record, src, indicator)
            )
            observations.extend(obs)
            table_rows.extend(row_data)
            table_columns.extend(column_data)
            table_cells.extend(cell_data)
            table_metadata.append(metadata)
            issues.extend(source_issues)
    if not records:
        raise ValueError("No all_figures*.json or all_tables*.json records were found.")
    indicators = make_indicators(observations, sources)

    # Model-facing energy views. Keep these long-format: capacity, generation,
    # balances, sales and supply remain separate measures with explicit units.
    energy_rows = [
        r for r in observations if r.get("domain") in {"energy", "electricity", "gas"}
    ]
    mix_terms = ("installed_capacity", "electricity_generation", "electricity_mix")
    mix_rows = [
        r
        for r in energy_rows
        if any(term in str(r.get("indicator_id", "")) for term in mix_terms)
    ]

    # Per-indicator datasets are queryable slices of the exact same canonical
    # observation schema; no separate transformations or value changes occur.
    by_indicator: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in observations:
        by_indicator[
            (
                str(row.get("domain") or "unmapped"),
                str(row.get("indicator_id") or "unknown"),
            )
        ].append(row)

    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(
        tempfile.mkdtemp(prefix=output.name + "_staging_", dir=str(output.parent))
    )
    try:
        csv_write(stage / "master" / "sources.csv", SOURCE_FIELDS, sources)
        csv_write(
            stage / "master" / "observations.csv", OBSERVATION_FIELDS, observations
        )
        csv_write(stage / "master" / "indicators.csv", INDICATOR_FIELDS, indicators)
        csv_write(stage / "master" / "figure_metadata.csv", FIGURE_FIELDS, figures)
        csv_write(stage / "tables" / "table_rows.csv", TABLE_ROW_FIELDS, table_rows)
        csv_write(
            stage / "tables" / "table_columns.csv", TABLE_COLUMN_FIELDS, table_columns
        )
        csv_write(stage / "tables" / "table_cells.csv", TABLE_CELL_FIELDS, table_cells)
        csv_write(
            stage / "tables" / "table_metadata.csv",
            TABLE_METADATA_FIELDS,
            table_metadata,
        )
        csv_write(stage / "quality" / "validation_issues.csv", ISSUE_FIELDS, issues)
        csv_write(
            stage / "datasets" / "energy_tunisia.csv", OBSERVATION_FIELDS, energy_rows
        )
        csv_write(
            stage / "datasets" / "electricity_mix.csv", OBSERVATION_FIELDS, mix_rows
        )
        for (domain, ident), rows in sorted(by_indicator.items()):
            csv_write(
                stage / "datasets" / domain / f"{ident}.csv", OBSERVATION_FIELDS, rows
            )
        summary = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "input_source_records": len(records),
            "figure_sources": sum(s["source_type"] == "figure" for s in sources),
            "table_sources": sum(s["source_type"] == "table" for s in sources),
            "observations": len(observations),
            "figure_metadata_records": len(figures),
            "table_rows": len(table_rows),
            "table_columns": len(table_columns),
            "table_cells_all_statuses": len(table_cells),
            "indicators": len(indicators),
            "energy_tunisia_rows": len(energy_rows),
            "electricity_mix_rows": len(mix_rows),
            "unmapped_sources": sum(s["domain"] == "unmapped" for s in sources),
            "unmapped_observations": sum(
                r["domain"] == "unmapped" for r in observations
            ),
            "issues_by_code": dict(Counter(i["code"] for i in issues)),
            "source_reports": sorted({s["report"] for s in sources}),
            "note": "macro_tunisia, weather_tunisia, countries_energy and scenario_results are not fabricated; they require separate source/model inputs.",
        }
        (stage / "quality" / "conversion_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        readme = """TEIP combined CSV database\n\nmaster/observations.csv is the canonical long-format fact table.\nmaster/sources.csv is the provenance registry. Original JSON files remain the extraction archive.\ntables/table_cells.csv preserves observed, blank, dash and other cell statuses.\nmaster/figure_metadata.csv preserves chart descriptions, axes, legend, visible text, trends, comparisons and uncertainties.\ndatasets/energy_tunisia.csv and datasets/electricity_mix.csv are model-facing long-format views.\nUnmapped records are retained and listed in quality/validation_issues.csv for alias review.\nMacro, weather, international benchmark and scenario datasets require separate sourced inputs.\nCSV files use UTF-8 with BOM for compatibility with Excel.\n"""
        (stage / "README.txt").write_text(readme, encoding="utf-8")
        if dry_run:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            shutil.rmtree(stage, ignore_errors=True)
            return summary
        backup = None
        if output.exists():
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup = output.with_name(f"{output.name}_backup_{stamp}")
            if backup.exists():
                raise FileExistsError(
                    f"Refusing to overwrite existing backup: {backup}"
                )
            output.rename(backup)
        try:
            stage.rename(output)
        except Exception:
            if backup and backup.exists() and not output.exists():
                backup.rename(output)
            raise
        summary["output"] = str(output)
        if backup:
            summary["backup"] = str(backup)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return summary
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build one provenance-preserving database from TEIP figure and table JSON exports."
    )
    parser.add_argument(
        "--root",
        default=str(DEFAULT_ROOT),
        help="reports_parsed root containing annual report folders",
    )
    parser.add_argument(
        "--input-dir",
        help="Optional folder containing all_figures*.json and all_tables*.json; overrides --root for discovery",
    )
    parser.add_argument(
        "--output", default=str(DEFAULT_OUTPUT), help="Combined database output folder"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Build in a temporary folder, print counts, and leave output untouched",
    )
    args = parser.parse_args(argv)
    root = Path(args.root).expanduser()
    output = Path(args.output).expanduser()
    input_dir = Path(args.input_dir).expanduser() if args.input_dir else None
    try:
        paths = discover_files(root, input_dir, output)
        if not paths:
            raise FileNotFoundError(
                f"No matching JSON exports found under {input_dir or root}"
            )
        records, discovery_issues = load_records(paths, input_dir or root)
        # Import/discovery errors are included in the completed database report.
        write_database(
            records, output, dry_run=args.dry_run, loader_issues=discovery_issues
        )
        print(f"Scanned {len(paths)} JSON export files.")
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
