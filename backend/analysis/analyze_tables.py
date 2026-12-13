#!/usr/bin/env python3
"""TEIP table vision extraction. Python 3.10+, standard library only.

Images: <report>/tables/*.png (or --input custom folder)
Output: <report>/tables/vlm_analysis/{name}.json, all_tables.json,
        observations.csv, cells.csv, validation_issues.csv, run_summary.json
No automatic edits to figure JSON/database. Responses are provisional.
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import mimetypes
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from backend.analysis.table_layout import (
    extract_spatial_layout,
    format_spatial_evidence,
)
from backend.config import PARSED as DEFAULT_PARSED

ROOT = DEFAULT_PARSED
MODEL = "google/gemma-4-31b-it"
API_URL = "https://openrouter.ai/api/v1/chat/completions"
SCHEMA = "teip.table_vision.v2"
EXTS = {".png", ".jpg", ".jpeg", ".webp"}
SYSTEM = """You extract structured numerical data from cropped STEG annual-report TABLE images. Respond with one valid JSON object only (no markdown). Never invent figures, columns, years, units, or zeroes. The precomputed OCR spatial grid is authoritative for row/column placement; use the image only to verify or correct OCR text. Do not infer structure from printed rules. Preserve ALL observed rows, including negative amounts, percent columns, subtotals, footnotes and nested headings. Distinguish missing from zero and dash. Output concise JSON; do NOT waste output tokens on narratives. Numerical values must preserve sign, decimal precision and visible units. Dates belong to table columns, not necessarily the report publication year."""
PROMPT = """Extract the table as a faithful machine-readable matrix for CSV/analytics.
report_id: {report}
filename_title: {title}
Required JSON schema:
{{
 "title":"...", "table_type":"energy_balance|time_series|multi_year_comparison|financial_statement|category_breakdown|operational_indicators|other",
 "unit_context":"GWh|MW|ktep|kTM|DT|other|null", "language":"French", "year_context":null,
 "columns":[{{"column_id":"c2015","label":"2015","kind":"year|percentage|percentage_variation|absolute_variation|share|index|text|value|other","year":2015,"unit":"GWh","base_year":null}}],
 "rows":[{{"row_id":"r001","label":"Exact source row label","parent_row_id":null,"level":0,"role":"heading|component|subtotal|total|adjustment|note|other","section":"Exact heading or null","cells":{{"c2015":{{"raw":"1 234,5","value":1234.5,"status":"observed|blank|dash|unreadable","note":null}}}}}}],
 "footnotes":[],"uncertainties":[],"confidence":"high|medium|low"
}}
Precomputed spatial grid and OCR evidence (verify spelling and values against image; do not change grid layout):
{spatial_evidence}
CRITICAL RULES:
1. 'columns' contains EVERY distinct printed numeric column, in visual order. IDs are unique and stable. For columns '2013', '2014', '2015', give year and kind=year. For 'Var %' use kind=percentage_variation, unit='%'; for 'Part %' use kind=share, unit='%'. Variations and shares are NOT additional observation years. For base-100 indices preserve base_year.
2. 'rows' is in visual top-to-bottom order, retaining all actual heading, detail, subtotal and total lines. Never collapse different rows or omit a historical year. Each cell uses its COLUMN ID, not a year guessed from the label. If one row/column has no numerical value, omit that cell or use status=blank, value=null.
3. Preserve hierarchy with parent_row_id referencing an existing earlier row, level=0 for top-level, level=1 or higher for indented child categories. Totals and subtotals must be role=total/subtotal, NOT independent additive components. Section headings should have role=heading. Never sum across levels to create additional values.
4. Reproduce digits exactly. French spaces separate thousands, comma indicates decimals. Parentheses around numbers mean negative in financial accounts: '(229 759 037)' -> value=-229759037 and raw='(229 759 037)'. Preserve printed '-' as status=dash, value=null; an actual printed 0 remains value=0. No multiplication by 1000 or unit changes.
5. Unit may vary BY COLUMN. For MW/GWh/ktep/DT numeric year columns use the printed unit; percentage and variation columns are different measures. Do not confuse financial DT with MDT; kTM with ktep.
6. Balance tables may have TWO parallel sections or two independently labelled 2015 columns: create unique IDs such as supply_2015 and consumption_2015 (both year=2015), and link each row to its relevant section. Preserve equivalent totals without deduplicating across sections.
7. Keep section labels and precise figures visible. Extract footnotes and abbreviations as text; don't treat footnote definitions as numbers.
8. Do NOT output verbose explanations; prioritize ALL cells. If table is long, favor filling columns/rows fully rather than prose. Never fabricate remaining cells if output is truncated.
9. Define a logical row from the pattern of aligned cells, not from each OCR baseline and not only from printed rules. Use x positions to identify column bands; use vertical spacing, indentation, and repeated alignment to decide whether text belongs to a new row or continues a cell.
10. Use the fixed spatial grid below as the row/cell boundary source. It already has the maximum inferred column count padded across every logical row. Keep each text fragment in its supplied cell; do not add or remove rows or columns based on printed lines.
11. The grid may include a text-label column as its first spatial column. Use that column for row labels where appropriate; the remaining grid columns are data columns. Do not discard a column just because some rows have an empty cell there.
12. Example of the required grouping: visual baselines `kkkkk | ahmed | 56`, then `      | rami |   `, then `nnn   | selma | 23` form two logical rows: `kkkkk | ahmed rami | 56` and `nnn | selma | 23`. The grid provided to you is the required grouping; verify OCR spelling and values against the image, but do not regroup based on physical rules.
Return exactly one complete JSON object."""


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def key():
    v = os.getenv("OPENROUTER_API_KEY", "").strip()
    if v:
        return v
    for p in [Path.cwd() / ".env", Path(__file__).resolve().parent / ".env"]:
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            m = re.match(r"^\s*(?:export\s+)?OPENROUTER_API_KEY\s*=\s*(.+?)\s*$", line)
            if m:
                return m.group(1).strip().strip("'\"")
    return ""


def parse_response(c):
    if isinstance(c, list):
        c = "\n".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in c)
    if isinstance(c, dict):
        return c
    c = str(c or "").strip()
    c = re.sub(r"^```(?:json)?\s*|\s*```$", "", c, flags=re.I)
    a, b = c.find("{"), c.rfind("}")
    for v in (c, c[a : b + 1] if a >= 0 and b > a else ""):
        try:
            o = json.loads(v)
            if isinstance(o, dict):
                return o
        except (ValueError, TypeError):
            pass
    return None


def validate(obj):
    if (
        not isinstance(obj, dict)
        or not isinstance(obj.get("columns"), list)
        or not isinstance(obj.get("rows"), list)
    ):
        return ["Missing columns or rows arrays"]
    problems = []
    ids = set()
    row_ids = set()
    for c in obj["columns"]:
        if (
            not isinstance(c, dict)
            or not isinstance(c.get("column_id"), str)
            or not c["column_id"]
        ):
            problems.append("Column missing column_id")
            continue
        if c["column_id"] in ids:
            problems.append("Duplicate column_id " + c["column_id"])
        ids.add(c["column_id"])
    for i, r in enumerate(obj["rows"]):
        if not isinstance(r, dict):
            problems.append("Invalid row at " + str(i))
            continue
        rid = r.get("row_id")
        if not isinstance(rid, str) or not rid:
            problems.append("Missing row_id at " + str(i))
            continue
        if rid in row_ids:
            problems.append("Duplicate row_id " + rid)
        if r.get("parent_row_id") and r["parent_row_id"] not in row_ids:
            problems.append("Missing or forward parent for " + rid)
        row_ids.add(rid)
        cells = r.get("cells", {})
        if not isinstance(cells, dict):
            problems.append("Invalid cells " + rid)
            continue
        for cid, cell in cells.items():
            if cid not in ids:
                problems.append("Unknown column " + cid + " in " + rid)
            if not isinstance(cell, dict):
                problems.append("Invalid cell " + rid + "/" + cid)
                continue
            value = cell.get("value")
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, (int, float))
            ):
                problems.append("Non-numeric value " + rid + "/" + cid)
    if not obj["columns"] or not obj["rows"]:
        problems.append("Empty extracted table")
    return problems


def send(image, report, title, api_key, args, spatial_layout):
    mime = mimetypes.guess_type(image.name)[0] or "image/png"
    encoded = base64.b64encode(image.read_bytes()).decode("ascii")
    spatial_evidence = format_spatial_evidence(spatial_layout)
    payload = {
        "model": args.model,
        "temperature": 0,
        "max_tokens": args.max_tokens,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": PROMPT.format(
                            report=report,
                            title=title,
                            spatial_evidence=spatial_evidence,
                        ),
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{encoded}"},
                    },
                ],
            },
        ],
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    for attempt in range(args.retries + 1):
        request = urllib.request.Request(
            API_URL,
            data=data,
            method="POST",
            headers={
                "Authorization": "Bearer " + api_key,
                "Content-Type": "application/json",
                "HTTP-Referer": "https://localhost/teip",
                "X-Title": "TEIP Table Analyzer",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=args.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as ex:
            body = ex.read().decode("utf-8", "replace")[:2000]
            if ex.code not in {429, 500, 502, 503, 504} or attempt >= args.retries:
                raise RuntimeError(f"HTTP {ex.code}: {body}") from ex
            try:
                retry = float(ex.headers.get("Retry-After", "0"))
            except (TypeError, ValueError):
                retry = 0
            time.sleep(max(retry, min(2 ** (attempt + 1), 60)) + random.uniform(0, 0.2))
        except (urllib.error.URLError, TimeoutError):
            if attempt >= args.retries:
                raise
            time.sleep(min(2 ** (attempt + 1), 60))
    raise RuntimeError("Request failed")


def title_from_name(stem, report):
    return (
        re.sub(r"^" + re.escape(report) + r"_p\d+_table\d+_?", "", stem, flags=re.I)
        .replace("_", " ")
        .strip()
        or stem
    )


def page_from_name(stem):
    m = re.search(r"(?:^|_)p(\d+)(?:_|$)", stem, re.I)
    return int(m.group(1)) if m else None


def save_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def export(records, out):
    observations = []
    cells = []
    issues = []
    for rec in records:
        img = rec.get("source_image", "")
        page = rec.get("page")
        report = rec.get("report", "")
        a = rec.get("analysis")
        if rec.get("status") != "success" or not isinstance(a, dict):
            issues.append(
                dict(
                    source_image=img,
                    issue="analysis_missing",
                    detail=rec.get("status", "unknown"),
                )
            )
            continue
        cols = {
            c["column_id"]: c
            for c in a.get("columns", [])
            if isinstance(c, dict) and c.get("column_id")
        }
        for i, r in enumerate(a.get("rows", []), 1):
            rid = r.get("row_id", str(i))
            section = r.get("section") or ""
            role = r.get("role", "other")
            parent = r.get("parent_row_id") or ""
            for cid, cell in (r.get("cells") or {}).items():
                if not isinstance(cell, dict):
                    continue
                c = cols.get(cid, {})
                v = cell.get("value")
                state = cell.get("status") or (
                    "observed" if isinstance(v, (int, float)) else "blank"
                )
                basic = dict(
                    report=report,
                    report_year=report_year(report),
                    source_image=img,
                    page=page,
                    source_json=img.rsplit(".", 1)[0] + ".json",
                    table_type=a.get("table_type"),
                    section=section,
                    row_id=rid,
                    row_label=r.get("label"),
                    parent_row_id=parent,
                    level=r.get("level", 0),
                    aggregation_role=role,
                    column_id=cid,
                    column_label=c.get("label"),
                    column_kind=c.get("kind"),
                    observation_year=c.get("year"),
                    unit=c.get("unit") or a.get("unit_context"),
                    base_year=c.get("base_year"),
                    raw_value=cell.get("raw"),
                    value=v,
                    cell_status=state,
                    validation_status="pending_review",
                    notes=cell.get("note"),
                )
                cells.append(basic)
                if (
                    state == "observed"
                    and isinstance(v, (int, float))
                    and not isinstance(v, bool)
                ):
                    observations.append(basic)
                elif state in ("unreadable", "observed"):
                    issues.append(
                        dict(
                            source_image=img,
                            issue="missing_or_invalid_cell",
                            detail=f"{rid}/{cid}: {state}/{v}",
                        )
                    )
        for problem in validate(a):
            issues.append(
                dict(source_image=img, issue="schema_validation", detail=problem)
            )
        for uncertainty in a.get("uncertainties", []):
            issues.append(
                dict(
                    source_image=img, issue="model_uncertainty", detail=str(uncertainty)
                )
            )
    fields = [
        "report",
        "report_year",
        "source_image",
        "page",
        "source_json",
        "table_type",
        "section",
        "row_id",
        "row_label",
        "parent_row_id",
        "level",
        "aggregation_role",
        "column_id",
        "column_label",
        "column_kind",
        "observation_year",
        "unit",
        "base_year",
        "raw_value",
        "value",
        "cell_status",
        "validation_status",
        "notes",
    ]
    save_csv(out / "observations.csv", fields, observations)
    save_csv(out / "cells.csv", fields, cells)
    save_csv(out / "validation_issues.csv", ["source_image", "issue", "detail"], issues)
    return dict(
        numerical_observations=len(observations),
        all_cells=len(cells),
        validation_issues=len(issues),
    )


def report_year(report):
    m = re.search(r"(?<!\d)(20\d\d)(?!\d)", report)
    return int(m.group(1)) if m else None


def main():
    p = argparse.ArgumentParser(
        description="TEIP - analyze cropped report tables using Gemma via OpenRouter"
    )
    p.add_argument(
        "report", nargs="?", help="Report ID (e.g. Rapport_Annuel_steg_2025_fr)"
    )
    p.add_argument("--root", default=str(ROOT))
    p.add_argument("--input", help="Folder containing table images")
    p.add_argument("--output", help="Result directory (default: <input>/vlm_analysis)")
    p.add_argument("--files", nargs="+", help="Exact table image basenames to analyze")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--model", default=MODEL)
    p.add_argument("--max-tokens", type=int, default=12000)
    p.add_argument("--timeout", type=int, default=240)
    p.add_argument("--retries", type=int, default=2)
    p.add_argument("--delay", type=float, default=2)
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument(
        "--rebuild-only",
        action="store_true",
        help="Rebuild combined JSON and CSV from individual files, no API requests",
    )
    a = p.parse_args()
    if not a.input and not a.report:
        p.error("Specify report or --input")
    inp = Path(a.input) if a.input else Path(a.root) / a.report / "tables"
    # If figures_filtered/tables is where inspector saves, it can be passed with --input.
    if not inp.is_dir():
        p.error(f"Input folder missing: {inp}")
    report = a.report or inp.parent.name
    out = Path(a.output) if a.output else inp / "vlm_analysis"
    images = sorted(
        (f for f in inp.iterdir() if f.is_file() and f.suffix.lower() in EXTS),
        key=lambda f: f.name.lower(),
    )
    if a.files:
        named = set(a.files)
        available = {x.name for x in images}
        missing = named - available
        if missing:
            p.error("Unknown --files: " + ", ".join(sorted(missing)))
        images = [i for i in images if i.name in named]
    if a.limit > 0:
        images = images[: a.limit]
    print(
        f"Report: {report}\nInput: {inp}\nOutput: {out}\nFound/selected: {len(images)}"
    )
    if a.dry_run:
        for im in images:
            print(" WOULD ANALYZE", im.name)
        return 0
    api_key = "" if a.rebuild_only else key()
    if not a.rebuild_only and not api_key:
        p.error("OPENROUTER_API_KEY missing: set environment variable or .env")
    out.mkdir(parents=True, exist_ok=True)
    done = 0
    skipped = 0
    failed = 0
    invalid = 0
    if not a.rebuild_only:
        for n, im in enumerate(images, 1):
            path = out / (im.stem + ".json")
            digest = hashlib.sha256(im.read_bytes()).hexdigest()
            if not a.overwrite and path.exists():
                try:
                    saved = read_json(path)
                    if (
                        saved.get("schema_version") == SCHEMA
                        and saved.get("status") == "success"
                        and isinstance(saved.get("analysis"), dict)
                        and not validate(saved["analysis"])
                        and (
                            not saved.get("image_sha256")
                            or saved.get("image_sha256") == digest
                        )
                    ):
                        print(f"[{n}/{len(images)}] SKIP success: {im.name}")
                        skipped += 1
                        continue
                except (OSError, ValueError):
                    pass
            print(f"[{n}/{len(images)}] ANALYZE: {im.name}", flush=True)
            start = time.time()
            try:
                spatial_layout = extract_spatial_layout(im)
                if not spatial_layout.get("available") or not spatial_layout.get(
                    "column_count"
                ):
                    raise RuntimeError(
                        spatial_layout.get(
                            "note",
                            "OCR did not produce a spatial grid; install/check Tesseract.",
                        )
                    )
                print(
                    f"  spatial grid: {spatial_layout.get('word_count', 0)} words, {spatial_layout.get('column_count')} columns, {len(spatial_layout.get('grid_rows') or [])} logical rows, {len(spatial_layout.get('continuation_merges') or [])} merged continuations"
                )
                response = send(
                    im,
                    report,
                    title_from_name(im.stem, report),
                    api_key,
                    a,
                    spatial_layout,
                )
                ch = response.get("choices") or []
                if not ch:
                    raise RuntimeError("API response has no choices")
                content = (ch[0].get("message") or {}).get("content", "")
                parsed = parse_response(content)
                problems = validate(parsed)
                status = (
                    "success"
                    if not problems
                    else "unstructured_response"
                    if parsed is None
                    else "invalid_structure"
                )
                rec = dict(
                    schema_version=SCHEMA,
                    report=report,
                    source_image=im.name,
                    source_image_path=str(im),
                    page=page_from_name(im.stem),
                    title_from_filename=title_from_name(im.stem, report),
                    model_requested=a.model,
                    model_used=response.get("model"),
                    analyzed_at=now(),
                    status=status,
                    analysis=parsed,
                    spatial_layout=spatial_layout,
                    raw_model_response=content if status != "success" else None,
                    validation_errors=problems,
                    usage=response.get("usage"),
                    error=None,
                    duration_seconds=round(time.time() - start, 2),
                    image_sha256=digest,
                )
                # Preserve previously successful file if new attempt is invalid; save failed attempt separately.
                if status == "success":
                    write_json(path, rec)
                    done += 1
                else:
                    write_json(out / (im.stem + ".failed.json"), rec)
                    invalid += 1
                print(
                    f"  {status}, rows={len(parsed.get('rows', [])) if isinstance(parsed, dict) else 0}"
                )
            except Exception as ex:
                msg = str(ex)
                failed += 1
                write_json(
                    out / (im.stem + ".failed.json"),
                    dict(
                        schema_version=SCHEMA,
                        report=report,
                        source_image=im.name,
                        status="error",
                        error=msg,
                        at=now(),
                    ),
                )
                print(f" ERROR: {msg[:500]}", file=sys.stderr)
                if "HTTP 429" in msg:
                    print(
                        "Rate limit reached; stopping. Successful results already saved.",
                        file=sys.stderr,
                    )
                    break
            if a.delay > 0:
                time.sleep(a.delay)
    records = []
    for f in sorted(out.glob("*.json")):
        if f.name in {"all_tables.json", "run_summary.json"} or f.name.endswith(
            ".failed.json"
        ):
            continue
        try:
            v = read_json(f)
        except (OSError, ValueError):
            continue
        if (
            isinstance(v, dict)
            and str(v.get("schema_version", "")).startswith("teip.table_vision.")
            and v.get("source_image")
            and v.get("status") == "success"
        ):
            records.append(v)
    write_json(out / "all_tables.json", records)
    summary = export(records, out)
    summary.update(
        report=report,
        source_folder=str(inp),
        output_folder=str(out),
        successful_this_run=done,
        skipped_successes=skipped,
        failed_this_run=failed,
        invalid_this_run=invalid,
        successful_tables_available=len(records),
        generated_at=now(),
    )
    write_json(out / "run_summary.json", summary)
    print(
        "Saved",
        len(records),
        "tables;",
        summary["numerical_observations"],
        "observations;",
        summary["validation_issues"],
        "validation notes",
    )
    return 1 if failed or invalid else 0


if __name__ == "__main__":
    raise SystemExit(main())
