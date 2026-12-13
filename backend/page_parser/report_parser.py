"""Text-first page rendering: reuses v2.1 per-line OCR and retains geometry for precise title association."""

import json
from pathlib import Path

import pymupdf as fitz

from .heading_detector import detect
from .text_recovery import recover_page_text


def parse_report(pdf: Path, out: Path, settings, force=False, progress_callback=None):
    pages = out / "pages"
    texts = out / "text"
    meta = out / "metadata"
    for p in (pages, texts, meta):
        p.mkdir(parents=True, exist_ok=True)
    with fitz.open(pdf) as doc:
        summary = []
        total_pages = len(doc)
        if progress_callback:
            progress_callback(0, total_pages, None, "started")
        for index, page in enumerate(doc):
            if progress_callback:
                progress_callback(index, total_pages, None, "checking")
            n = index + 1
            stem = f"page_{n:03d}"
            image = pages / (stem + ".png")
            md = texts / (stem + ".md")
            raw = texts / (stem + "_layout_raw.md")
            geo = meta / (stem + "_text_regions.json")
            qual = meta / (stem + "_text_quality.json")
            if not force and all(p.exists() for p in (image, md, geo, qual, raw)):
                summary.append({"page": n, "status": "cached"})
                if progress_callback:
                    progress_callback(n, total_pages, n, "cached")
                continue
            pix = page.get_pixmap(
                dpi=settings.render_dpi, alpha=False, colorspace=fitz.csRGB
            )
            pix.save(str(image))
            native = page.get_text("text", sort=True)
            repaired, provenance = recover_page_text(page, native, settings)
            quality_lines = provenance.get("lines", [])
            blocks = page.get_text("dict", sort=True)["blocks"]
            fonts = {}
            for bi, b in enumerate(blocks):
                if b.get("type") != 0:
                    continue
                for li, line in enumerate(b.get("lines", [])):
                    spans = line.get("spans", [])
                    if spans:
                        fonts[(bi, li)] = {
                            "font_size": max(s.get("size", 10) for s in spans),
                            "bold": any(
                                "bold" in s.get("font", "").lower() for s in spans
                            ),
                        }
            records = []
            for q in quality_lines:
                f = fonts.get((q["block_index"], q["line_index"]), {})
                records.append(
                    {
                        "text": q.get("selected_text", q["native_text"]),
                        "native_text": q["native_text"],
                        "bbox": q["bbox"],
                        "font_size": f.get("font_size", 10),
                        "bold": f.get("bold", False),
                        "method": q.get("method", "native"),
                        "block_index": q["block_index"],
                        "line_index": q["line_index"],
                    }
                )
            # Pages consisting solely of images still retain full page OCR in markdown.
            if not records and repaired.strip():
                records = [
                    {
                        "text": repaired,
                        "bbox": [0, 0, page.rect.width, page.rect.height],
                        "font_size": 10,
                        "bold": False,
                        "method": "ocr_page_fallback",
                        "heading_level": 0,
                    }
                ]
            detect(records)
            chunks = []
            last_block = None
            for r in records:
                if last_block is not None and r.get("block_index") != last_block:
                    chunks.append("")
                level = r.get("heading_level", 0)
                chunks.append(
                    (("#" * level) + " " if level else "") + r["text"].strip()
                )
                last_block = r.get("block_index")
            md.write_text("\n".join(chunks).strip() + "\n", encoding="utf-8")
            raw.write_text(native, encoding="utf-8")
            geo.write_text(
                json.dumps(
                    {
                        "page": n,
                        "page_width": page.rect.width,
                        "page_height": page.rect.height,
                        "lines": records,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            # full provenance is retained for later audits
            qual.write_text(
                json.dumps(provenance, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            summary.append(
                {
                    "page": n,
                    "lines": len(records),
                    "repaired_lines": provenance.get("repaired_lines", 0),
                    "status": "parsed",
                }
            )
            if progress_callback:
                progress_callback(n, total_pages, n, "parsed")
            print(
                f"[TEXT] {pdf.stem} page {n}/{len(doc)}: {len(records)} lines; OCR repaired {provenance.get('repaired_lines', 0)}",
                flush=True,
            )
        (meta / "report.json").write_text(
            json.dumps(
                {
                    "report": pdf.stem,
                    "source_pdf": str(pdf.resolve()),
                    "page_count": len(doc),
                    "pages": summary,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return len(doc)
