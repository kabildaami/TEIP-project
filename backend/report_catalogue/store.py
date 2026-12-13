from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import quote

from backend.config import PARSED, REPORTS
from backend.errors import InvalidInput, Missing

ALLOWED = {".png", ".jpg", ".jpeg", ".webp"}


def valid_report(report):
    if not re.fullmatch(r"Rapport_Annuel_steg_(?:19|20)\d{2}_[A-Za-z]{2,5}", report):
        raise InvalidInput("Invalid report identifier")
    return report


def report_path(report):
    return REPORTS / (valid_report(report) + ".pdf")


def output_path(report):
    return PARSED / valid_report(report)


def json_records(path):
    if not path.is_file():
        return []
    try:
        obj = json.loads(path.read_text(encoding="utf-8-sig"))
        return obj if isinstance(obj, list) else []
    except (ValueError, OSError):
        return []


def discover():
    REPORTS.mkdir(parents=True, exist_ok=True)
    PARSED.mkdir(parents=True, exist_ok=True)
    names = {
        p.stem
        for p in REPORTS.glob("Rapport_Annuel_steg_*_fr.pdf")
        if re.fullmatch(r"Rapport_Annuel_steg_(?:19|20)\d{2}_fr", p.stem)
    }
    names.update(
        p.name
        for p in PARSED.glob("Rapport_Annuel_steg_*_fr")
        if p.is_dir() and re.fullmatch(r"Rapport_Annuel_steg_(?:19|20)\d{2}_fr", p.name)
    )
    return sorted(names, reverse=True)


def sources_for(report, kind):
    root = output_path(report)
    if kind == "figure":
        for candidate in (
            root / "figures_filtered" / "charts_for_extraction",
            root / "figures_filtered",
            root / "figures",
        ):
            if candidate.is_dir() and any(
                f.suffix.lower() in ALLOWED for f in candidate.iterdir() if f.is_file()
            ):
                return candidate
        return root / "figures_filtered" / "charts_for_extraction"
    return root / "tables"


def visual_dirs(report, kind):
    root = output_path(report)
    if kind == "table":
        return [root / "tables"]
    return [
        root / "figures_filtered" / "charts_for_extraction",
        root / "figures_filtered",
        root / "figures",
    ]


def list_visuals(report, kind):
    found = {}
    for folder in visual_dirs(report, kind):
        if folder.is_dir():
            for x in folder.iterdir():
                if x.is_file() and x.suffix.lower() in ALLOWED:
                    found.setdefault(x.name, x)
    # Inspector selections may be saved to a different subdirectory.
    index = output_path(report) / "metadata" / "selected_objects.json"
    if index.is_file():
        try:
            for row in json.loads(index.read_text(encoding="utf-8")):
                if row.get("kind") != kind or not row.get("image"):
                    continue
                candidate = (output_path(report) / row["image"]).resolve()
                if (
                    candidate.is_relative_to(output_path(report).resolve())
                    and candidate.is_file()
                    and candidate.suffix.lower() in ALLOWED
                ):
                    found.setdefault(candidate.name, candidate)
        except (OSError, ValueError):
            pass
    return sorted(found.values(), key=lambda x: x.name.casefold())


def display_name(path):
    title = (
        re.sub(
            r"^Rapport_Annuel_steg_\d{4}_fr_p\d+_(?:fig|table)\d+_",
            "",
            path.stem,
            flags=re.I,
        )
        .replace("_", " ")
        .strip()
    )
    return title or path.stem


def meta_for(report, kind):
    base = output_path(report)
    path = base / (
        "tables/vlm_analysis/all_tables.json"
        if kind == "table"
        else "figures_filtered/vlm_analysis/all_figures.json"
    )
    return {r.get("source_image"): r for r in json_records(path)}


def find_image(report, kind, name):
    if kind not in ("figure", "table"):
        raise InvalidInput("Invalid visual type")
    if not name or Path(name).name != name or "\\" in name:
        raise InvalidInput("Invalid image name")
    for candidate in list_visuals(report, kind):
        if candidate.name == name:
            return candidate
    raise Missing("Visual not found")


def make_visual(r, k, p, rec):
    page = re.search(r"_p(\d+)_", p.name)
    return {
        "id": f"{r}|{k}|{p.name}",
        "report": r,
        "short_report": "steg_" + r.split("_")[3],
        "kind": k,
        "name": p.name,
        "title": display_name(p),
        "page": int(page.group(1)) if page else None,
        "status": rec.get("status", "not_analyzed"),
        "analysis_status": rec.get("status", "not_analyzed"),
        "url": f"/api/visual/{quote(r)}/{k}/{quote(p.name)}",
        "csv_url": f"/api/csv/{quote(r)}/{k}/{quote(p.name)}",
        "image_url": f"/api/visual/{quote(r)}/{k}/{quote(p.name)}",
    }


def visual_analysis_json(report, kind, name):
    """Resolve the exact JSON for one image, never look up generic master CSVs."""
    source = sources_for(report, kind)
    folders = [
        source / "vlm_analysis",
        output_path(report)
        / ("tables" if kind == "table" else "figures_filtered")
        / "vlm_analysis",
    ]
    for folder in dict.fromkeys(folders):
        candidate = folder / (Path(name).stem + ".json")
        if candidate.is_file():
            try:
                obj = json.loads(candidate.read_text(encoding="utf-8-sig"))
                if (
                    isinstance(obj, dict)
                    and obj.get("source_image", name) == name
                    and obj.get("status") == "success"
                ):
                    return obj
            except (OSError, ValueError):
                pass
        combined = folder / (
            "all_tables.json" if kind == "table" else "all_figures.json"
        )
        for obj in json_records(combined):
            if (
                isinstance(obj, dict)
                and obj.get("source_image") == name
                and obj.get("status") == "success"
            ):
                return obj
    return None
