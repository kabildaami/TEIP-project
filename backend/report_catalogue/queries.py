from __future__ import annotations

from collections import Counter

from backend.errors import InvalidInput
from backend.report_catalogue.store import (
    discover,
    list_visuals,
    make_visual,
    meta_for,
    output_path,
    report_path,
    valid_report,
)


def reports():
    return [
        {
            "id": r,
            "label": "STEG " + r.split("_")[3],
            "pdf_present": report_path(r).is_file(),
            "parsed": (output_path(r) / "metadata" / "report.json").is_file(),
            "figures": len(list_visuals(r, "figure")),
            "tables": len(list_visuals(r, "table")),
        }
        for r in discover()
    ]


def visuals(report: str = "", kind: str = "", q: str = ""):
    out = []
    for r in [valid_report(report)] if report else discover():
        for k in ["figure", "table"] if not kind else [kind]:
            if k not in ("figure", "table"):
                raise InvalidInput("Invalid type")
            meta = meta_for(r, k)
            for p in list_visuals(r, k):
                v = make_visual(r, k, p, meta.get(p.name, {}))
                if (
                    q
                    and q.casefold()
                    not in (v["title"] + " " + v["short_report"]).casefold()
                ):
                    continue
                out.append(v)
    return {
        "items": out,
        "count": len(out),
        "by_type": dict(Counter(x["kind"] for x in out)),
    }
