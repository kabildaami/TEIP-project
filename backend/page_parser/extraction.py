"""Human-selected clip extraction; semantic filenames, rotations, provenance and CSV previews."""

import csv
import io
import json
import re
import unicodedata
import uuid

import pymupdf as fitz
from PIL import Image


def clean_title(title):
    """Use a readable, Windows-safe, sentence-case ASCII title in filenames."""
    s = unicodedata.normalize("NFKC", title or "").strip()
    s = re.sub(r'[#*`\\/:?"<>|\x00-\x1f]+', " ", s)
    # Strip accents for consistent cross-report ASCII filenames (CLÉS -> cles).
    s = "".join(
        c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)
    )
    s = re.sub(r"\s+", " ", s).strip(" .-_")
    # Remove all-caps styling without changing the actual words.
    s = s.lower()
    if s:
        s = s[0].upper() + s[1:]
    return s[:95].rstrip(" .-_") or "Untitled"


def _same_wrapped_heading(upper, lower):
    """Only combine adjacent lines belonging to the SAME heading level."""
    level = lower.get("heading_level", 0)
    if not level or upper.get("heading_level", 0) != level:
        return False
    a, b = upper.get("bbox"), lower.get("bbox")
    if not a or not b:
        return False
    # Almost the same column; neither line may be a distant title.
    left_gap = abs(a[0] - b[0])
    horizontal_overlap = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    min_width = max(1, min(a[2] - a[0], b[2] - b[0]))
    vertical_gap = b[1] - a[3]
    font = max(float(upper.get("font_size", 10)), float(lower.get("font_size", 10)))
    return (
        0 <= vertical_gap <= max(16, font * 1.3)
        and (left_gap <= 22 or horizontal_overlap / min_width >= 0.55)
        and len(upper.get("text", "").strip()) <= 140
        and len(lower.get("text", "").strip()) <= 140
    )


def nearest_title(meta_path, page_number, rect):
    p = meta_path / f"page_{page_number:03d}_text_regions.json"
    if not p.exists():
        return {"title": "", "source": "unavailable"}
    lines = json.loads(p.read_text(encoding="utf-8")).get("lines", [])
    lines = sorted(lines, key=lambda line: (line.get("bbox") or [0, 0, 0, 0])[1])
    candidates = []
    for i, line in enumerate(lines):
        b = line.get("bbox") or [0, 0, 0, 0]
        if b[3] > rect.y0 + 3:
            continue
        overlap = max(0, min(rect.x1, b[2]) - max(rect.x0, b[0]))
        if overlap / max(1, b[2] - b[0]) < 0.30:
            continue
        d = rect.y0 - b[3]
        if d > 220:
            continue
        level = line.get("heading_level", 0)
        value = line.get("text", "").strip()
        if not value or len(value) > 140:
            continue
        score = (2.2 if level else 0) - d / 60
        if level or d < 45:
            candidates.append((score, i, d))
    if not candidates:
        return {"title": "", "source": "no_nearby_heading"}
    _, idx, distance = max(candidates, key=lambda item: item[0])
    best = lines[idx]
    parts = [best.get("text", "").strip()]
    # Join immediately preceding lines that are truly continuations of a
    # wrapped heading; never combine headings with different levels.
    while (
        idx > 0 and len(parts) < 5 and _same_wrapped_heading(lines[idx - 1], lines[idx])
    ):
        idx -= 1
        parts.insert(0, lines[idx].get("text", "").strip())
    return {
        "title": clean_title(" ".join(parts)),
        "source": "preceding_heading"
        if best.get("heading_level")
        else "preceding_text",
        "distance_pts": round(distance, 1),
        "heading_level": best.get("heading_level", 0),
    }


def extract_image(pdf, page_number, bbox, rotation, dpi=300):
    with fitz.open(pdf) as doc:
        page = doc[page_number - 1]
        rect = fitz.Rect(bbox) & page.rect
        if rect.is_empty or rect.width < 5 or rect.height < 5:
            raise ValueError("Selection is too small or outside the PDF page")
        pix = page.get_pixmap(clip=rect, dpi=dpi, alpha=False, colorspace=fitz.csRGB)
        image = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
    if rotation:
        image = image.rotate(-rotation, expand=True)
    return image, rect


def _tabulate_native(page, rect):
    """Try PyMuPDF native table finder constrained to selection."""
    try:
        found = page.find_tables(clip=rect, strategy="lines")
        tables = list(found.tables)
        if not tables:
            found = page.find_tables(
                clip=rect, strategy="text", min_words_vertical=2, min_words_horizontal=2
            )
            tables = list(found.tables)
        if tables:
            selected = max(tables, key=lambda t: t.row_count * t.col_count)
            rows = selected.extract()
            if rows and len(rows) >= 2 and len(rows[0]) >= 2:
                return rows, "native_pdf_table"
    except Exception:
        pass
    return None, None


def _ocr_table(image):
    """Best-effort OCR TSV -> line rows; flagged explicitly as unverified, never pretend aligned CSV."""
    from .text_recovery import _configured_tesseract

    t = _configured_tesseract()
    installed = set(t.get_languages(config=""))
    lang = "fra" if "fra" in installed else ("eng" if "eng" in installed else None)
    if not lang:
        raise RuntimeError("Tesseract OCR language data (fra or eng) is missing")
    data = t.image_to_data(
        image, lang=lang, config="--psm 6", output_type=t.Output.DICT
    )
    groups = {}
    for i, word in enumerate(data["text"]):
        word = (word or "").strip()
        if not word:
            continue
        k = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        groups.setdefault(k, []).append((data["left"][i], word))
    rows = [
        [" ".join(w for _, w in sorted(words))] for _, words in sorted(groups.items())
    ]
    return rows, "ocr_lines_unstructured"


def extract_table(pdf, page_number, rect, rotated_image, rotation):
    with fitz.open(pdf) as doc:
        page = doc[page_number - 1]
        # Native table finder is invalid if visual table needs rotation.
        if rotation == 0:
            rows, method = _tabulate_native(page, rect)
            if rows:
                return rows, method
        try:
            return _ocr_table(rotated_image)
        except Exception as exc:
            return [
                ["Table structure not recovered. Review the saved crop."]
            ], "extraction_failed: " + str(exc)


def csv_bytes(rows):
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def selection_to_bbox(box, page):
    # Client sends normalized 0..1 fractions of the unrotated original page.
    x0, y0, x1, y1 = [float(box[x]) for x in ("x0", "y0", "x1", "y1")]
    if not all(0 <= v <= 1 for v in (x0, y0, x1, y1)) or x1 <= x0 or y1 <= y0:
        raise ValueError("Invalid normalized selection")
    return fitz.Rect(
        x0 * page.rect.width,
        y0 * page.rect.height,
        x1 * page.rect.width,
        y1 * page.rect.height,
    )


def next_number(manifest, kind, page):
    return 1 + max(
        [
            int(r["sequence"])
            for r in manifest
            if r.get("kind") == kind and r.get("page") == page
        ]
        or [0]
    )


def save_selection(pdf, report_dir, kind, page, box, rotation, title_override=None):
    if kind not in ("table", "figure"):
        raise ValueError("Choose table or figure")
    if rotation not in (0, 90, 180, 270):
        raise ValueError("Rotation must be 0, 90, 180 or 270")
    meta = report_dir / "metadata"
    meta.mkdir(parents=True, exist_ok=True)
    with fitz.open(pdf) as doc:
        if not 1 <= page <= len(doc):
            raise ValueError("Page out of range")
        rect = selection_to_bbox(box, doc[page - 1])
    title_info = nearest_title(meta, page, rect)
    title = clean_title(
        title_override
        if title_override is not None and title_override.strip()
        else title_info["title"]
    )
    image, rect = extract_image(pdf, page, list(rect), rotation)
    manifest_path = meta / "selected_objects.json"
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest_path.exists()
        else []
    )
    seq = next_number(manifest, kind, page)
    suffix = "table" if kind == "table" else "fig"
    base = f"{pdf.stem}_p{page:03d}_{suffix}{seq:03d}_{title}"
    target = report_dir / (
        "tables" if kind == "table" else "figures_filtered/charts_for_extraction"
    )
    target.mkdir(parents=True, exist_ok=True)
    crop = target / (base + ".png")
    image.save(crop)
    csv_name = None
    method = "manual_crop"
    if kind == "table":
        rows, method = extract_table(pdf, page, rect, image, rotation)
        csv_file = target / (base + ".csv")
        csv_file.write_bytes(csv_bytes(rows))
        csv_name = csv_file.name
    entry = {
        "id": str(uuid.uuid4()),
        "kind": kind,
        "report": pdf.stem,
        "page": page,
        "sequence": seq,
        "title": title,
        "title_source": "manual"
        if title_override and title_override.strip()
        else title_info["source"],
        "bbox": [round(x, 2) for x in rect],
        "rotation": rotation,
        "image": crop.relative_to(report_dir).as_posix(),
        "csv": str((target / csv_name).relative_to(report_dir).as_posix())
        if csv_name
        else None,
        "extraction_method": method,
        "verification": "needs_review" if kind == "table" else "selected",
        "source_pdf": str(pdf),
    }
    manifest.append(entry)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return entry


def _manifest_file(report_dir):
    return report_dir / "metadata" / "selected_objects.json"


def _load_entry(report_dir, item_id):
    path = _manifest_file(report_dir)
    manifest = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    for index, entry in enumerate(manifest):
        if entry.get("id") == item_id:
            return path, manifest, index, entry
    raise LookupError("Saved item not found")


def _artifact_path(report_dir, relative):
    if not relative:
        return None
    root = report_dir.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Unsafe artifact path")
    return path


def rename_saved_item(report_dir, item_id, requested_title):
    """Rename both image and CSV, maintaining the manifest's stable ID."""
    title = clean_title(requested_title)
    if not requested_title or not requested_title.strip() or title == "Untitled":
        raise ValueError("Enter a non-empty title")
    path, manifest, index, item = _load_entry(report_dir, item_id)
    kind = item["kind"]
    page = int(item["page"])
    seq = int(item["sequence"])
    report = item["report"]
    suffix = "table" if kind == "table" else "fig"
    stem = f"{report}_p{page:03d}_{suffix}{seq:03d}_{title}"
    moves = []
    for field, extension in [("image", ".png"), ("csv", ".csv")]:
        source = _artifact_path(report_dir, item.get(field))
        if source is None:
            continue
        if not source.is_file():
            raise ValueError(f"Missing source artifact: {source.name}")
        target = source.with_name(stem + extension)
        if target != source and target.exists():
            raise ValueError(f"Filename already exists: {target.name}")
        moves.append((field, source, target))
    changed = []
    try:
        for field, source, target in moves:
            if source != target:
                source.rename(target)
                changed.append((source, target))
            item[field] = target.relative_to(report_dir).as_posix()
        item["title"] = title
        item["title_source"] = "manual_rename"
        manifest[index] = item
        path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        for source, target in reversed(changed):
            if target.exists():
                target.rename(source)
        raise
    return item


def delete_saved_item(report_dir, item_id):
    """Delete the selected crop/CSV only, never the original PDF or rendered pages."""
    path, manifest, index, item = _load_entry(report_dir, item_id)
    for field in ("image", "csv"):
        target = _artifact_path(report_dir, item.get(field))
        if target and target.is_file():
            target.unlink()
    manifest.pop(index)
    path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {"deleted": item_id, "kind": item["kind"]}
