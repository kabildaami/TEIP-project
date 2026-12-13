"""Span/line-level PDF font-encoding repair using targeted OCR.

Native glyph-to-Unicode corruption frequently produces printable garbage (e.g.
'NG EQODWUVKDNG' for 'le combustible'). Replacement-char checks alone miss it.
Original native text, proposed OCR and provenance are retained for every line.
"""

from __future__ import annotations

import io
import os
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

import pymupdf as fitz

# Small, intentionally general French function-word vocabulary. Used only as an
# anomaly signal: absence does not imply that a passage is incorrect.
FRENCH_WORDS = set(
    (
        "le la les de des du un une et en au aux sur pour par avec dans "
        "que qui sont cette ces son sa ses plus mais entre afin ainsi "
        "comme depuis lors des dont été est ont était être deux de "
        "production électricité gaz nature naturel au cours année "
        "consommation énergie niveau quantité steG"
    )
    .lower()
    .split()
)
ODD_GLYPHS = set("Ʒ©ǣǥ®¢¨¤�")
BAD_CODEPOINTS = set("\ufffd\ufffe\uffff")
TOKEN_RE = re.compile(r"[A-Za-zÀ-ÿƷǣǥ©®]+", re.UNICODE)


def de_shift(text: str) -> str:
    """Diagnostic Caesar -2 for damaged uppercase PDF font encodings."""
    chars = []
    for ch in text:
        if "A" <= ch <= "Z":
            chars.append(chr((ord(ch) - ord("A") - 2) % 26 + ord("a")))
        else:
            chars.append(ch)
    return "".join(chars)


def lexical_ratio(text: str) -> float:
    words = [w.lower() for w in TOKEN_RE.findall(text)]
    return sum(w in FRENCH_WORDS for w in words) / max(len(words), 1)


def quality(text: str) -> dict:
    visible = [ch for ch in text if not ch.isspace()]
    if not visible:
        return {
            "status": "empty",
            "characters": 0,
            "replacement_ratio": 0.0,
            "private_use_ratio": 0.0,
            "suspicion_score": 0.0,
            "reason": "empty",
        }
    total = len(visible)
    replacement = (
        sum(
            ch in BAD_CODEPOINTS or (ord(ch) < 32 and ch not in "\n\t")
            for ch in visible
        )
        / total
    )
    private = sum(unicodedata.category(ch) == "Co" for ch in visible) / total
    odd = sum(ch in ODD_GLYPHS for ch in visible) / total
    words = TOKEN_RE.findall(text)
    upper = sum(len(w) > 1 and w.upper() == w for w in words) / max(1, len(words))
    french = lexical_ratio(text)
    shifted = lexical_ratio(de_shift(text))
    # Strong pattern: native uppercased gibberish decodes to French after -2.
    shift_signal = (
        len(words) >= 3
        and upper >= 0.60
        and shifted >= 0.18
        and shifted > french + 0.10
    )
    # Unicode-valid, but uncommon glyphs are embedded in substitution streams.
    glyph_signal = odd >= 0.015 and len(words) >= 3
    status = (
        "corrupt"
        if replacement >= 0.015 or private >= 0.04 or shift_signal or glyph_signal
        else "usable"
    )
    reasons = []
    if replacement >= 0.015:
        reasons.append("replacement_chars")
    if private >= 0.04:
        reasons.append("private_use_glyphs")
    if shift_signal:
        reasons.append("shifted_font_substitution")
    if glyph_signal:
        reasons.append("unusual_substitution_glyphs")
    return {
        "status": status,
        "characters": total,
        "replacement_ratio": round(replacement, 4),
        "private_use_ratio": round(private, 4),
        "odd_glyph_ratio": round(odd, 4),
        "french_word_ratio": round(french, 4),
        "shifted_word_ratio": round(shifted, 4),
        "suspicion_score": round(
            max(replacement, private, odd, float(shift_signal)), 4
        ),
        "reason": ",".join(reasons) or "none",
    }


def _configured_tesseract():
    import pytesseract

    if os.name == "nt":
        path = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
        if path.is_file():
            pytesseract.pytesseract.tesseract_cmd = str(path)
    return pytesseract


def _ocr_clip(page, bbox, dpi, languages, psm=6):
    from PIL import Image

    tess = _configured_tesseract()
    rect = fitz.Rect(bbox) & page.rect
    if rect.is_empty or rect.width < 2 or rect.height < 2:
        return "", None
    pix = page.get_pixmap(clip=rect, dpi=dpi, alpha=False, colorspace=fitz.csRGB)
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    try:
        installed = set(tess.get_languages(config=""))
    except Exception:
        installed = {"eng"}
    requested = [x for x in languages.split("+") if x in installed]
    # Never let missing Arabic traineddata disable French OCR.
    if not requested:
        requested = [x for x in ("fra", "eng", "ara") if x in installed]
    if not requested:
        raise RuntimeError("No Tesseract OCR language data installed")
    lang = "+".join(requested)
    text = tess.image_to_string(img, lang=lang, config=f"--oem 3 --psm {psm}")
    return text.strip(), lang


def _line_records(page):
    """Use per-line geometry: mixed native/garbled paragraphs can be repaired."""
    output = []
    blocks = page.get_text("dict", sort=True).get("blocks", [])
    for bi, block in enumerate(blocks):
        if block.get("type") != 0:
            continue
        for li, line in enumerate(block.get("lines", [])):
            spans = line.get("spans", [])
            text = "".join(span.get("text", "") for span in spans)
            if not text.strip():
                continue
            b = fitz.Rect(line["bbox"]) & page.rect
            fonts = list(dict.fromkeys(span.get("font", "") for span in spans))
            output.append(
                {
                    "block_index": bi,
                    "line_index": li,
                    "native_text": text,
                    "bbox": [float(x) for x in b],
                    "fonts": fonts,
                }
            )
    return output


def _ocr_box(page, box, settings, psm=7):
    return _ocr_clip(page, box, settings.ocr_dpi, settings.ocr_languages, psm)


def recover_page_text(page, native_text, settings):
    """Return recovered reading-order text and detailed provenance.

    `native_text` is retained for comparison; PDF's own line boxes are preferred
    for targeted fixes because Markdown layout detection can rearrange spans.
    """
    lines = _line_records(page)
    if not lines:
        try:
            ocr, language = _ocr_box(page, page.rect, settings, psm=3)
            chosen = ocr if ocr.strip() else native_text
            return chosen, {
                "method": "ocr_page_fallback" if ocr.strip() else "native",
                "ocr_language": language,
                "native_quality": quality(native_text),
                "repaired_lines": 0,
                "line_count": 0,
                "lines": [],
            }
        except Exception as exc:
            return native_text, {
                "method": "native_ocr_failed",
                "error": str(exc),
                "native_quality": quality(native_text),
                "lines": [],
            }
    bad_indices = set()
    for i, line in enumerate(lines):
        line["quality"] = quality(line["native_text"])
        if line["quality"]["status"] == "corrupt":
            bad_indices.add(i)
    # Opportunistically detect suspicious fonts if multiple lines using that font
    # are corrupted. This catches short damaged lines which lack enough tokens.
    fonts = defaultdict(lambda: [0, 0])
    for line in lines:
        for font in line["fonts"]:
            fonts[font][0] += 1
            fonts[font][1] += line["quality"]["status"] == "corrupt"
    for i, line in enumerate(lines):
        if any(
            fonts[f][0] >= 2 and fonts[f][1] / fonts[f][0] >= 0.6 for f in line["fonts"]
        ):
            bad_indices.add(i)
    repaired = 0
    attempted = 0
    errors = []
    result = []
    for i, line in enumerate(lines):
        native = line["native_text"]
        selected = native
        line["method"] = "native"
        line["ocr_text"] = ""
        line["ocr_language"] = None
        if i in bad_indices:
            attempted += 1
            b = fitz.Rect(line["bbox"])
            # Small padding for ascenders/diacritics, stay on the same line.
            clip = fitz.Rect(b.x0 - 3, b.y0 - 3, b.x1 + 3, b.y1 + 3) & page.rect
            try:
                candidate, lang = _ocr_box(page, clip, settings, psm=7)
                line["ocr_text"] = candidate
                line["ocr_language"] = lang
                q = quality(candidate)
                # Native may include a few perfectly readable spans; OCR is
                # accepted only if it looks better and is not itself corrupted.
                if (
                    candidate
                    and q["status"] == "usable"
                    and (
                        lexical_ratio(candidate) >= lexical_ratio(native)
                        or line["quality"]["replacement_ratio"] >= 0.015
                        or line["quality"].get("odd_glyph_ratio", 0) >= 0.015
                    )
                ):
                    selected = candidate
                    line["method"] = "ocr_line"
                    repaired += 1
                else:
                    line["method"] = "native_flagged_unrecovered"
            except Exception as exc:
                line["method"] = "native_ocr_failed"
                line["ocr_error"] = str(exc)
                errors.append(str(exc))
        line["selected_text"] = selected
        result.append(selected.strip())
    # Preserve block boundaries rather than merging disconnected sections.
    out = []
    prev = None
    for line in lines:
        if prev is not None and prev != line["block_index"]:
            out.append("")
        out.append(line["selected_text"].strip())
        prev = line["block_index"]
    return "\n".join(out).strip(), {
        "method": "hybrid_line_ocr" if attempted else "native_lines",
        "native_quality": quality(native_text),
        "line_count": len(lines),
        "suspicious_lines": len(bad_indices),
        "ocr_attempted_lines": attempted,
        "repaired_lines": repaired,
        "unrecovered_lines": attempted - repaired,
        "ocr_errors": list(dict.fromkeys(errors)),
        "lines": lines,
    }
