"""Export ONE analyzed TEIP table as a readable, source-shaped CSV.

Preserves table column order, hierarchy via indentation, subtotals, and variation columns.
Usage: python -m backend.analysis.visual_csv_tables path/to/table.json --output /path/table.csv
"""

from __future__ import annotations

from backend.analysis.csv_writer import export_file


def rows_from_table(doc):
    if doc.get("status") not in (None, "success"):
        raise ValueError("Table analysis is not successful")
    a = doc.get("analysis") or doc
    columns = a.get("columns") or []
    rows = a.get("rows") or []
    if not columns or not rows:
        raise ValueError("No table rows or columns in the analysis")
    ids = []
    labels = []
    seen = {}
    for i, col in enumerate(columns):
        if not isinstance(col, dict):
            continue
        cid = col.get("column_id")
        if not cid:
            continue
        label = str(col.get("label") or cid)
        year = col.get("year")
        if (
            not year
            and col.get("kind") in ("share", "percentage", "percentage_share")
            and i > 0
        ):
            year = (
                columns[i - 1].get("year") if isinstance(columns[i - 1], dict) else None
            )
        if year and str(year) not in label:
            label = f"{label} {year}"
        unit = col.get("unit") or a.get("unit_context") or ""
        if unit and str(unit).strip() not in label:
            label = f"{label} ({unit})"
        seen[label] = seen.get(label, 0) + 1
        if seen[label] > 1:
            label = f"{label} [{seen[label]}]"
        ids.append(cid)
        labels.append(label)
    header = ["Category"] + labels
    output = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        cells = row.get("cells") or {}
        if not isinstance(cells, dict):
            continue
        level = row.get("level", 0)
        try:
            level = max(0, min(8, int(level)))
        except (ValueError, TypeError):
            level = 0
        name = ("  " * level) + str(row.get("label") or "")
        if not name.strip():
            continue
        values = []
        for cid in ids:
            cell = cells.get(cid)
            if isinstance(cell, dict):
                value = cell.get("value")
                if value is None and cell.get("status") not in (
                    "missing",
                    "unreadable",
                ):
                    value = cell.get("raw")
            else:
                value = cell
            values.append("" if value is None else value)
        # Preserve section headings without numeric values, matching visual layout.
        if any(v != "" for v in values) or row.get("role") == "heading":
            output.append([name] + values)
    if not output:
        raise ValueError("No usable table cells")
    # Where the source is a side-by-side balance with two distinct value columns,
    # leave other-side cells blank (matching original visual).
    return header, output


if __name__ == "__main__":
    export_file(rows_from_table)
