"""Export ONE analyzed TEIP figure as a human-readable, visual-only CSV.

Usage: python -m backend.analysis.visual_csv_figures path/to/figure.json --output /path/chart.csv
No API calls, no source columns, and no modification of master databases.
"""

from __future__ import annotations

from backend.analysis.csv_writer import export_file


def payload(doc):
    if doc.get("status") not in (None, "success"):
        raise ValueError("Figure analysis is not successful")
    a = doc.get("analysis") or doc
    if not isinstance(a, dict):
        raise ValueError("Invalid figure analysis")
    return a


def _value(x):
    if isinstance(x, bool):
        return ""
    if isinstance(x, (float, int)):
        return x
    if isinstance(x, str):
        s = x.strip().replace("\u202f", "").replace(" ", "").replace(",", ".")
        try:
            return float(s) if "." in s else int(s)
        except ValueError:
            return x
    return ""


def rows_from_figure(doc):
    a = payload(doc)
    points = a.get("data_points") or a.get("visible_values") or []
    if not isinstance(points, list):
        raise ValueError("No valid figure data points")
    output = []
    seen = set()
    for item in points:
        if not isinstance(item, dict):
            continue
        value = _value(item.get("value"))
        if value == "" or value is None:
            continue
        label = (
            item.get("series")
            or item.get("series_name")
            or item.get("indicator")
            or "Value"
        )
        period = (
            item.get("category_or_time")
            or item.get("category")
            or item.get("year")
            or item.get("x")
            or ""
        )
        unit = item.get("unit") or (a.get("y_axis") or {}).get("unit") or ""
        record = (str(period), str(label), str(unit), value)
        if record in seen:
            continue
        seen.add(record)
        output.append(record)
    if not output:
        raise ValueError("No numeric points extracted in this figure JSON")
    # Figures with several series get a spreadsheet-style pivot: one row per category, one column per series.
    # A value's unit is retained in its column header, avoiding mixed-unit ambiguity.
    cols = []
    keys = []
    values = {}
    collision = False
    for period, label, unit, value in output:
        key = (label, unit)
        if key not in keys:
            keys.append(key)
            cols.append(f"{label} ({unit})" if unit else label)
        cell = (period, key)
        if cell in values and values[cell] != value:
            collision = True
        values[cell] = value
    if collision or len(set(cols)) != len(cols):
        return ["Category", "Series", "Value", "Unit"], [
            [p, s, v, u] for p, s, u, v in output
        ]
    periods = list(dict.fromkeys(p for p, _, _, _ in output))
    header = ["Category"] + cols
    body = [[p] + [values.get((p, k), "") for k in keys] for p in periods]
    # A pie chart often has the same generic category for all slices: display series as rows.
    if (
        len(periods) == 1
        and len(keys) > 1
        and all(p == periods[0] for p, _, _, _ in output)
    ):
        if len(set(u for _, _, u, _ in output)) == 1:
            return [
                "Category",
                f"Value ({output[0][2]})" if output[0][2] else "Value",
            ], [[s, v] for _, s, _, v in output]
    return header, body


if __name__ == "__main__":
    export_file(rows_from_figure)
