"""Conservative font/layout heading detection; preserves native line bboxes."""

import re
from statistics import median


def detect(lines):
    sizes = [
        x.get("font_size", 10) for x in lines if len(x.get("text", "").strip()) > 25
    ]
    baseline = median(sizes) if sizes else 10
    for l in lines:
        text = l["text"].strip()
        size = l.get("font_size", baseline)
        if not text or len(text) > 145 or len(text.split()) > 19 or text.count("|") > 2:
            l["heading_level"] = 0
            continue
        bold = l.get("bold", False)
        caps = text.isupper() and len(text) > 5 and len(text.split()) >= 2
        if size >= baseline * 1.48:
            level = 1
        elif size >= baseline * 1.20:
            level = 2
        elif (bold or caps) and size >= baseline * 0.92 and len(text) < 105:
            level = 3
        else:
            level = 0
        if re.search(r"\b(?:FG|NG|EQODWUVKDNG|RCTV|OCPCI)\b|[Ʒǣǥ]", text):
            level = 0
        l["heading_level"] = level
    return lines
