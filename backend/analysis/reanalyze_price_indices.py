#!/usr/bin/env python3
"""Safely replace ONLY STEG page 68/69 chart analyses, and update all_figures.json.
Uses analyze_figures.py. No changes unless BOTH API responses pass validation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from backend.analysis.analyze_figures import MODEL, dump, key_from_env, process_image
from backend.config import PARSED as DEFAULT_PARSED

FILES = (
    "Rapport_Annuel_steg_2015_fr_p068_fig001_Evolution comparee des indices de prix ht-mt et industriels (base 100 = 2000).png",
    "Rapport_Annuel_steg_2015_fr_p069_fig001_Evolution comparee des indices de prix bt et de consommation familiale (base 100 = 2000).png",
)
REPORT = "Rapport_Annuel_steg_2015_fr"
DEFAULT_INPUT = DEFAULT_PARSED / REPORT / "figures_filtered" / "charts_for_extraction"


def main():
    p = argparse.ArgumentParser(
        description="Reanalyze exactly two price-index figures; atomically prepare two JSON results and all_figures.json"
    )
    p.add_argument(
        "--input", default=str(DEFAULT_INPUT), help="Folder holding both source PNGs"
    )
    p.add_argument(
        "--output",
        help="Folder holding old individual JSON and all_figures.json; default: input parent/vlm_analysis",
    )
    p.add_argument("--max-tokens", type=int, default=8500)
    p.add_argument("--model", default=MODEL)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    folder = Path(args.input).expanduser().resolve()
    out = (
        Path(args.output).expanduser().resolve()
        if args.output
        else folder.parent / "vlm_analysis"
    )
    missing = [name for name in FILES if not (folder / name).is_file()]
    if missing:
        p.error("Source images not found: " + str(missing))
    all_path = out / "all_figures.json"
    if not all_path.is_file():
        p.error(f"Existing all_figures.json not found: {all_path}")
    try:
        records = json.loads(all_path.read_text(encoding="utf-8"))
    except Exception as exc:
        p.error(f"Could not parse all_figures.json: {exc}")
    if not isinstance(records, list):
        p.error("all_figures.json must contain a list")
    for name in FILES:
        count = sum(
            isinstance(r, dict) and r.get("source_image") == name for r in records
        )
        if count != 1:
            p.error(f"Expected precisely one existing record for {name}; found {count}")
    print("Will request EXACTLY TWO chart analyses, only after dry-run inspection.")
    print("Model:", args.model, "\nInput:", folder, "\nOutput:", out)
    for name in FILES:
        print(" -", name)
    if args.dry_run:
        return 0
    key = key_from_env()
    if not key:
        p.error(
            "OPENROUTER_API_KEY missing; set environment or put .env next to scripts"
        )
    new = []
    stage_dir = out / "reanalysis_staging"
    for name in FILES:
        image = folder / name
        fingerprint = hashlib.sha256(image.read_bytes()).hexdigest()
        cache = stage_dir / f"{image.stem}.json"
        result = None
        if cache.is_file():
            try:
                cached = json.loads(cache.read_text(encoding="utf-8"))
                if (
                    cached.get("status") == "success"
                    and cached.get("model_requested") == args.model
                    and cached.get("image_sha256") == fingerprint
                    and cached.get("analysis") is not None
                ):
                    result = cached
                    print("Reusing cached successful result:", name)
            except (ValueError, OSError):
                pass
        if result is None:
            # 2000-2015 inclusive, three series x 16 = 48 data point slots; null values allowed.
            result = process_image(
                image,
                REPORT,
                None,
                key,
                model=args.model,
                max_tokens=args.max_tokens,
                retries=1,
                expected_years=range(2000, 2016),
            )
            if result["status"] == "success":
                result["image_sha256"] = fingerprint
                dump(cache, result)
        if result["status"] != "success":
            failure = out / "reanalysis_failures" / f"{Path(name).stem}.json"
            dump(failure, result)
            print("FAILED validation; saved diagnostics:", failure)
            print("Original individual files and all_figures.json were NOT changed.")
            print("Reason:", result["error"])
            return 1
        print(
            "Validated",
            name,
            ":",
            len(result["analysis"]["data_points"]),
            "points; cost:",
            (result.get("usage") or {}).get("cost"),
        )
        new.append(result)
    # Compute replacements in-memory; do not touch original records until BOTH succeed.
    byname = {r["source_image"]: r for r in new}
    updated = [
        byname.get(r.get("source_image"), r) if isinstance(r, dict) else r
        for r in records
    ]
    backup_dir = out / "backups" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_dir.mkdir(parents=True, exist_ok=False)
    paths = [all_path] + [out / f"{Path(n).stem}.json" for n in FILES]
    for src in paths:
        if src.exists():
            shutil.copy2(src, backup_dir / src.name)
    # stage validated files first, and update combined index last
    staged = []
    try:
        for r in new:
            file = out / f"{Path(r['source_image']).stem}.json"
            dump(file, r)
            staged.append(file)
        dump(all_path, updated)
    except Exception:
        for file in paths:
            backup = backup_dir / file.name
            if backup.exists():
                shutil.copy2(backup, file)
        raise
    print("\nSUCCESS. Both individual JSON files and all_figures.json updated.")
    print("Backup:", backup_dir)
    print("Combined:", all_path)
    print(
        "Reminder: numeric labels still need source-image verification before marked verified."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
