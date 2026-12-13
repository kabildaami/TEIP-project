"""Infer table cells from OCR text geometry without relying on drawn rules.

OCR supplies words and bounding boxes. This module uses horizontal gaps,
repeated x alignment, and vertical spacing to infer a fixed-width cell grid.
The original image remains available to TEIP for reading verification.
"""

from __future__ import annotations

from itertools import combinations
from pathlib import Path
from statistics import median
from typing import Any


def group_tokens_into_visual_lines(
    tokens: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Group OCR word boxes by baseline proximity."""
    normalized: list[dict[str, Any]] = []
    heights = []
    for token in tokens:
        text = str(token.get("text", "")).strip()
        try:
            x, y = int(token["left"]), int(token["top"])
            width, height = int(token["width"]), int(token["height"])
        except (KeyError, TypeError, ValueError):
            continue
        if not text or width <= 0 or height <= 0:
            continue
        word: dict[str, Any] = {
            "text": text,
            "x": x,
            "y": y,
            "w": width,
            "h": height,
            "cy": y + height / 2,
        }
        try:
            confidence = float(token.get("conf", -1))
        except (TypeError, ValueError):
            confidence = -1
        if confidence >= 0:
            word["conf"] = round(confidence, 1)
        normalized.append(word)
        heights.append(height)

    if not normalized:
        return []

    typical_height = median(heights)
    tolerance = max(3.0, typical_height * 0.55)
    lines: list[dict[str, Any]] = []
    for word in sorted(normalized, key=lambda item: (item["cy"], item["x"])):
        candidates = [
            line for line in lines if abs(word["cy"] - line["baseline_y"]) <= tolerance
        ]
        if not candidates:
            lines.append({"baseline_y": word["cy"], "words": [word]})
            continue
        line = min(candidates, key=lambda item: abs(word["cy"] - item["baseline_y"]))
        line["words"].append(word)
        line["baseline_y"] = median([part["cy"] for part in line["words"]])

    lines.sort(key=lambda line: line["baseline_y"])
    for line in lines:
        line["words"].sort(key=lambda item: item["x"])
    return lines


def _gap_threshold(lines: list[dict[str, Any]], typical_height: float) -> float:
    """Separate within-cell word gaps from larger inter-cell whitespace."""
    gaps = []
    for line in lines:
        words = line["words"]
        for left, right in zip(words, words[1:]):
            gap = right["x"] - (left["x"] + left["w"])
            if gap > 0:
                gaps.append(float(gap))
    if not gaps:
        return max(1.0, typical_height * 0.75)

    ordered = sorted(gaps)
    # A pronounced jump is the strongest evidence of a column boundary.
    jumps = [
        (ordered[i] / max(ordered[i - 1], 1.0), ordered[i - 1], ordered[i])
        for i in range(1, len(ordered))
    ]
    if jumps:
        ratio, low, high = max(jumps, key=lambda item: item[0])
        if ratio >= 1.8 and high >= typical_height * 0.8:
            return max(
                typical_height * 0.55, min((low * high) ** 0.5, typical_height * 2.0)
            )

    # When all observed gaps are wide (for example, a three-column row with no
    # prose), a font-relative threshold still recognizes each aligned cell.
    return max(1.0, typical_height * 0.75)


def _alignment_anchors(
    segmented_lines: list[list[list[dict[str, Any]]]], column_count: int
) -> list[float]:
    """Estimate column x anchors from the fullest repeated alignment patterns."""
    fullest = [cells for cells in segmented_lines if len(cells) == column_count]
    if not fullest:
        fullest = [max(segmented_lines, key=len)]
    anchors = []
    for column in range(column_count):
        starts = [cell[0]["x"] for cells in fullest for cell in [cells[column]] if cell]
        anchors.append(float(median(starts)) if starts else 0.0)
    return anchors


def _map_cells_to_columns(
    cells: list[list[dict[str, Any]]], anchors: list[float]
) -> list[str]:
    """Place sparse visual lines into the fixed column count by x alignment."""
    count = len(anchors)
    placed = [""] * count
    if not cells:
        return placed
    if len(cells) >= count:
        for index, cell in enumerate(cells[:count]):
            placed[index] = " ".join(token["text"] for token in cell).strip()
        return placed

    # Choose an ordered subset of column anchors that minimizes horizontal
    # displacement. Thus a one-cell continuation at x=column 2 stays in column 2.
    best_columns = None
    best_cost = None
    for chosen in combinations(range(count), len(cells)):
        cost = sum(
            abs(cells[i][0]["x"] - anchors[column]) for i, column in enumerate(chosen)
        )
        if best_cost is None or cost < best_cost:
            best_columns, best_cost = chosen, cost
    if best_columns is None:
        return placed
    for cell, column in zip(cells, best_columns):
        placed[column] = " ".join(token["text"] for token in cell).strip()
    return placed


def _should_merge_continuation(
    current: list[str],
    previous: list[str],
    current_baseline: float,
    previous_baseline: float,
    vertical_limit: float,
    next_line: list[str] | None,
) -> bool:
    occupied = [i for i, value in enumerate(current) if value]
    prior_occupied = [i for i, value in enumerate(previous) if value]
    if not occupied or not prior_occupied:
        return False
    if current_baseline - previous_baseline > vertical_limit:
        return False

    # A wrap is sparse, lands in already populated cells, and follows a row
    # with a broader alignment pattern. A subsequent full line confirms the
    # continuation boundary; at end-of-table, the same close-spacing pattern
    # is still accepted.
    sparse_limit = max(1, len(current) // 2)
    if len(occupied) > sparse_limit:
        return False
    if len(prior_occupied) < min(2, len(previous)):
        return False
    if not set(occupied).issubset(prior_occupied):
        return False
    if next_line is not None:
        next_occupied = sum(bool(value) for value in next_line)
        if next_occupied <= len(occupied):
            return False
    return True


def infer_spatial_grid(tokens: list[dict[str, Any]]) -> dict[str, Any]:
    """Infer a fixed-column logical grid from token positions and spacing.

    The column count is the largest number of gap-separated cell groups found
    on any visual baseline. Every baseline is then mapped into that same number
    of columns. Close, sparse continuation baselines are joined into the prior
    cell when their x alignment and vertical spacing support that reading.
    """
    visual_lines = group_tokens_into_visual_lines(tokens)
    heights = [token["h"] for line in visual_lines for token in line["words"]]
    typical_height = float(median(heights)) if heights else 0.0
    threshold = _gap_threshold(visual_lines, typical_height)

    segmented: list[list[list[dict[str, Any]]]] = []
    for line in visual_lines:
        cells: list[list[dict[str, Any]]] = []
        for word in line["words"]:
            if not cells:
                cells.append([word])
                continue
            prior = cells[-1][-1]
            gap = word["x"] - (prior["x"] + prior["w"])
            if gap > threshold:
                cells.append([word])
            else:
                cells[-1].append(word)
        segmented.append(cells)

    column_count = max((len(cells) for cells in segmented), default=0)
    if not column_count:
        return {
            "available": True,
            "column_count": 0,
            "typical_word_height": typical_height,
            "cell_gap_threshold": threshold,
            "visual_lines": [],
            "grid_rows": [],
            "continuation_merges": [],
        }

    anchors = _alignment_anchors(segmented, column_count)
    mapped_lines = [_map_cells_to_columns(cells, anchors) for cells in segmented]

    baseline_gaps = [
        visual_lines[i]["baseline_y"] - visual_lines[i - 1]["baseline_y"]
        for i in range(1, len(visual_lines))
        if visual_lines[i]["baseline_y"] > visual_lines[i - 1]["baseline_y"]
    ]
    typical_line_gap = float(median(baseline_gaps)) if baseline_gaps else typical_height
    vertical_limit = max(typical_height * 1.7, typical_line_gap * 1.25)

    logical_rows: list[dict[str, Any]] = []
    merges = []
    for index, (line, cells) in enumerate(zip(visual_lines, mapped_lines)):
        next_cells = mapped_lines[index + 1] if index + 1 < len(mapped_lines) else None
        previous = logical_rows[-1] if logical_rows else None
        merge = bool(
            previous
            and _should_merge_continuation(
                cells,
                previous["cells"],
                line["baseline_y"],
                previous["last_baseline_y"],
                vertical_limit,
                next_cells,
            )
        )
        if merge and previous:
            for column, text in enumerate(cells):
                if text:
                    previous["cells"][column] = (
                        previous["cells"][column] + " " + text
                    ).strip()
            previous["visual_lines"].append(index + 1)
            previous["last_baseline_y"] = line["baseline_y"]
            merges.append(
                {
                    "visual_line": index + 1,
                    "logical_row": len(logical_rows),
                    "columns": [i + 1 for i, value in enumerate(cells) if value],
                    "text": [value for value in cells if value],
                }
            )
        else:
            logical_rows.append(
                {
                    "cells": list(cells),
                    "visual_lines": [index + 1],
                    "baseline_y": line["baseline_y"],
                    "last_baseline_y": line["baseline_y"],
                }
            )

    grid_rows = [
        {
            "row_number": index + 1,
            "cells": row["cells"],
            "visual_lines": row["visual_lines"],
        }
        for index, row in enumerate(logical_rows)
    ]
    visible_lines = [
        {
            "visual_line": index + 1,
            "baseline_y": round(line["baseline_y"], 1),
            "tokens": [
                {
                    key: word[key]
                    for key in ("text", "x", "y", "w", "h", "conf")
                    if key in word
                }
                for word in line["words"]
            ],
            "cells": mapped_lines[index],
        }
        for index, line in enumerate(visual_lines)
    ]
    return {
        "available": True,
        "column_count": column_count,
        "column_x_anchors": [round(anchor, 1) for anchor in anchors],
        "typical_word_height": typical_height,
        "typical_line_gap": typical_line_gap,
        "cell_gap_threshold": round(threshold, 2),
        "visual_lines": visible_lines,
        "grid_rows": grid_rows,
        "continuation_merges": merges,
    }


def extract_spatial_layout(image_path: Path) -> dict[str, Any]:
    """Use optional Tesseract OCR to measure words and infer a fixed-width grid."""
    result: dict[str, Any] = {
        "available": False,
        "column_count": 0,
        "visual_lines": [],
        "grid_rows": [],
        "continuation_merges": [],
        "note": "OCR geometry unavailable; install Pillow and Tesseract to infer the grid.",
    }
    try:
        import pytesseract
        from PIL import Image
        from pytesseract import Output

        with Image.open(image_path) as image:
            width, height = image.size
            data = pytesseract.image_to_data(
                image, output_type=Output.DICT, config="--psm 6"
            )
    except Exception as exc:  # OCR failure must not block the existing analyzer
        result["note"] = (
            f"OCR geometry unavailable ({type(exc).__name__}); install/check Tesseract."
        )
        return result

    tokens = []
    for index, text in enumerate(data.get("text", [])):
        if not str(text).strip():
            continue
        tokens.append(
            {
                "text": text,
                "left": data["left"][index],
                "top": data["top"][index],
                "width": data["width"][index],
                "height": data["height"][index],
                "conf": data.get("conf", [])[index]
                if index < len(data.get("conf", []))
                else -1,
            }
        )

    grid = infer_spatial_grid(tokens)
    grid.update(
        available=True,
        image_width=width,
        image_height=height,
        word_count=len(tokens),
        note="Grid inferred from OCR word spacing and alignment; no printed rules are used.",
    )
    return grid


def format_spatial_evidence(layout: dict[str, Any], max_chars: int = 16000) -> str:
    """Format the inferred fixed grid and measured boxes for the VLM prompt."""
    if not layout.get("available"):
        return str(layout.get("note", "OCR geometry unavailable."))

    lines = [
        f"Measured OCR words: {layout.get('word_count', 0)}; image: {layout.get('image_width')}x{layout.get('image_height')} pixels.",
        f"Inferred spatial column count: {layout.get('column_count')} (maximum gap-separated cells on a visual baseline).",
        f"Column x anchors: {layout.get('column_x_anchors', [])}; cell gap threshold: {layout.get('cell_gap_threshold')} px.",
        "The grid below is padded to the same column count on every row and grouped only by text positions, whitespace, and baseline spacing.",
    ]
    for row in layout.get("grid_rows", []):
        cell_text = " | ".join(
            f"C{index + 1}={value!r}" for index, value in enumerate(row["cells"])
        )
        lines.append(
            f"Logical row {row['row_number']} (visual lines {row['visual_lines']}): {cell_text}"
        )
    merges = layout.get("continuation_merges") or []
    if merges:
        lines.append("Geometry merged these close, aligned continuation baselines:")
        for merge in merges:
            lines.append(
                f"- visual line {merge['visual_line']} -> logical row {merge['logical_row']}; "
                f"columns {merge['columns']}; text {merge['text']}"
            )

    text = "\n".join(lines)
    if len(text) > max_chars:
        return (
            text[:max_chars]
            + "\n[Spatial grid text truncated; use the full image for text verification.]"
        )
    return text
