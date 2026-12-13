#!/usr/bin/env python3
"""Merge two already-paid, successful TEIP figure analyses without API requests.
Backups use SHORT filenames to avoid Windows MAX_PATH errors.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from backend.config import PARSED as DEFAULT_PARSED

DEFAULT_REPORT = "Rapport_Annuel_steg_2015_fr"
DEFAULT_OUT = DEFAULT_PARSED / DEFAULT_REPORT / "figures_filtered" / "vlm_analysis"
EXPECTED = {
    "p068": "Rapport_Annuel_steg_2015_fr_p068_fig001_Evolution comparee des indices de prix ht-mt et industriels (base 100 = 2000).png",
    "p069": "Rapport_Annuel_steg_2015_fr_p069_fig001_Evolution comparee des indices de prix bt et de consommation familiale (base 100 = 2000).png",
}


def load_json(path: Path):
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def write_atomic(path: Path, obj, temp_basename: str):
    tmp = path.parent / temp_basename
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def check(payload: dict, key: str) -> None:
    if payload.get("source_image") != EXPECTED[key]:
        raise ValueError(
            f"{key}: unexpected source_image: {payload.get('source_image')}"
        )
    if payload.get("status") != "success" or not isinstance(
        payload.get("analysis"), dict
    ):
        raise ValueError(f"{key}: cached result is not successful")
    a = payload["analysis"]
    if a.get("figure_type") != "line_chart":
        raise ValueError(f"{key}: expected line chart")
    pts = a.get("data_points")
    if not isinstance(pts, list) or len(pts) != 48:
        raise ValueError(
            f"{key}: expected 48 data-point slots, got {len(pts) if isinstance(pts, list) else 'non-list'}"
        )
    groups = {}
    for p in pts:
        year = str(p.get("category_or_time", ""))
        if year not in {str(y) for y in range(2000, 2016)}:
            raise ValueError(f"{key}: unexpected year: {year}")
        series = str(p.get("series", ""))
        groups.setdefault(series, []).append(year)
    if len(groups) != 3 or any(
        len(v) != 16 or len(set(v)) != 16 for v in groups.values()
    ):
        raise ValueError(f"{key}: expected three unique annual series 2000–2015")


def main() -> int:
    p = argparse.ArgumentParser(
        description="Local-only cached price-index JSON update. No OpenRouter calls."
    )
    p.add_argument(
        "--output", default=str(DEFAULT_OUT), help="Existing vlm_analysis directory"
    )
    p.add_argument(
        "--page68",
        default=str(Path(__file__).parent / "page68.json"),
        help="Saved successful page 68 JSON",
    )
    p.add_argument(
        "--page69",
        default=str(Path(__file__).parent / "page69.json"),
        help="Saved successful page 69 JSON",
    )
    p.add_argument(
        "--dry-run", action="store_true", help="Validate and preview without writing"
    )
    args = p.parse_args()
    out = Path(args.output)
    combined = out / "all_figures.json"
    if not combined.is_file():
        p.error(f"Existing all_figures.json not found: {combined}")
    incoming = {
        "p068": load_json(Path(args.page68)),
        "p069": load_json(Path(args.page69)),
    }
    for key, obj in incoming.items():
        check(obj, key)
    records = load_json(combined)
    if not isinstance(records, list):
        p.error("all_figures.json must be a list")
    targets = {}
    for key, obj in incoming.items():
        idx = [
            i
            for i, r in enumerate(records)
            if isinstance(r, dict) and r.get("source_image") == EXPECTED[key]
        ]
        if len(idx) != 1:
            p.error(
                f"{key}: expected exactly one record in all_figures.json; found {len(idx)}"
            )
        targets[key] = idx[0]
    new_records = list(records)
    for key, index in targets.items():
        new_records[index] = incoming[key]
    if args.dry_run:
        for key, index in targets.items():
            print(f"{key}: replace combined record {index}; 48 data points")
        print(
            f"Would preserve {len(records) - 2} other combined records. API requests: 0"
        )
        return 0
    existing_individual = {}
    for key in incoming:
        image = EXPECTED[key]
        f = out / (Path(image).stem + ".json")
        existing_individual[key] = f
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = out / "_bk" / stamp
    backup.mkdir(parents=True, exist_ok=False)
    backed = {}
    for name, source in [
        ("index", combined),
        ("p068", existing_individual["p068"]),
        ("p069", existing_individual["p069"]),
    ]:
        if source.exists():
            dst = (
                backup
                / {
                    "index": "all_figures.json",
                    "p068": "p068.json",
                    "p069": "p069.json",
                }[name]
            )
            shutil.copy2(source, dst)
            backed[name] = dst
    written = []
    try:
        for key in ("p068", "p069"):
            write_atomic(existing_individual[key], incoming[key], f"__teip_{key}.tmp")
            written.append(key)
        write_atomic(combined, new_records, "__teip_index.tmp")
    except Exception:
        for name, source in [
            ("index", combined),
            ("p068", existing_individual["p068"]),
            ("p069", existing_individual["p069"]),
        ]:
            if name in backed:
                shutil.copy2(backed[name], source)
            elif name in written and source.exists():
                source.unlink()
        raise
    print(
        "SUCCESS: Updated both individual JSONs and all_figures.json. API requests: 0"
    )
    print(f"Backup: {backup}")
    print(f"Figures in combined JSON: {len(new_records)}")
    print(
        "NOTE: VLM values require image-level verification; successful JSON != verified numerical accuracy."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
