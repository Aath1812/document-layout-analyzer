"""Region-anchored document structure (spec §1.5 stretch goal) and LayoutLM-ready tokens.

    Page N
     ├── Title Region  -> Text String (Title)
     ├── Text Region   -> Structured Body Paragraphs
     ├── List Region   -> List items
     ├── Table Region  -> Tabular Text / Structured Cell Mapping (rows x cols grid)
     └── Figure Region -> Visual Asset (crop PNG URL) / Metadata

`layoutlm_tokens` emits words with boxes normalised to the 0-1000 grid LayoutLM (KDD 2020) expects, so the
layout regions + OCR can feed a LayoutLM model for semantic entity recognition (spec §10.1).
Word boxes are interpolated inside each OCR line box by character offset (marked `approx`).
"""

from __future__ import annotations

from statistics import median


def _bbox_of_quad(quad: list[list[float]]) -> list[float]:
    xs, ys = [p[0] for p in quad], [p[1] for p in quad]
    return [min(xs), min(ys), max(xs), max(ys)]


def _rows(lines: list[dict]) -> list[list[dict]]:
    """Group OCR line fragments into visual rows by vertical-centre proximity."""
    if not lines:
        return []
    items = sorted(lines, key=lambda ln: (ln["_b"][1] + ln["_b"][3]) / 2)
    tol = 0.6 * median([max(1.0, ln["_b"][3] - ln["_b"][1]) for ln in items])
    rows: list[list[dict]] = []
    for ln in items:
        yc = (ln["_b"][1] + ln["_b"][3]) / 2
        if rows:
            last = rows[-1]
            ryc = sum((x["_b"][1] + x["_b"][3]) / 2 for x in last) / len(last)
            if abs(yc - ryc) <= tol:
                last.append(ln)
                continue
        rows.append([ln])
    return [sorted(r, key=lambda ln: ln["_b"][0]) for r in rows]


def _column_anchors(rows: list[list[dict]], gap: float) -> list[float]:
    """1-D clustering of cell left edges -> column start positions."""
    xs = sorted(ln["_b"][0] for r in rows for ln in r)
    anchors: list[list[float]] = []
    for x in xs:
        if anchors and x - anchors[-1][-1] <= gap:
            anchors[-1].append(x)
        else:
            anchors.append([x])
    return [sum(a) / len(a) for a in anchors]


def table_cells(lines: list[dict]) -> dict:
    """Structured cell mapping for a table region from its OCR fragments."""
    for ln in lines:
        ln["_b"] = _bbox_of_quad(ln["quad"])
    rows = _rows(lines)
    if not rows:
        return {"rows": 0, "cols": 0, "cells": [], "grid": []}
    char_w = median([max(1.0, (ln["_b"][2] - ln["_b"][0]) / max(1, len(ln["text"]))) for r in rows for ln in r])
    anchors = _column_anchors(rows, gap=max(12.0, 3 * char_w))
    grid = [["" for _ in anchors] for _ in rows]
    cells = []
    for ri, row in enumerate(rows):
        for ln in row:
            ci = min(range(len(anchors)), key=lambda k: abs(anchors[k] - ln["_b"][0]))
            grid[ri][ci] = (grid[ri][ci] + " " + ln["text"]).strip()
            cells.append({"row": ri, "col": ci, "text": ln["text"], "bbox": [round(v, 1) for v in ln["_b"]]})
    for ln in lines:
        ln.pop("_b", None)
    return {"rows": len(rows), "cols": len(anchors), "cells": cells, "grid": grid}


def _paragraphs(lines: list[dict]) -> list[str]:
    """Join lines into paragraphs; a vertical gap larger than 1.2x the line height starts a new one."""
    if not lines:
        return []
    items = sorted(lines, key=lambda ln: (_bbox_of_quad(ln["quad"])[1], _bbox_of_quad(ln["quad"])[0]))
    h = median([max(1.0, _bbox_of_quad(ln["quad"])[3] - _bbox_of_quad(ln["quad"])[1]) for ln in items])
    paras, cur, last_bottom = [], [], None
    for ln in items:
        b = _bbox_of_quad(ln["quad"])
        if last_bottom is not None and b[1] - last_bottom > 1.2 * h and cur:
            paras.append(" ".join(cur))
            cur = []
        cur.append(ln["text"])
        last_bottom = b[3]
    if cur:
        paras.append(" ".join(cur))
    return paras


def page_structure(page: dict, crop_url: str) -> list[dict]:
    """page = PageRegions payload (camelCase). Returns one node per region in reading order."""
    lines_by_region: dict[str | None, list[dict]] = {}
    for ln in page.get("lines", []):
        lines_by_region.setdefault(ln.get("regionId"), []).append(dict(ln))
    nodes = []
    for r in sorted(page.get("regions", []), key=lambda x: x["readingOrder"]):
        b = r["bbox"]
        lines = lines_by_region.get(r["id"], [])
        node: dict = {
            "regionId": r["id"],
            "type": r["className"],
            "readingOrder": r["readingOrder"],
            "confidence": r["confidence"],
            "bbox": [b["xMin"], b["yMin"], b["xMax"], b["yMax"]],
        }
        cls = r["className"]
        if cls == "title":
            node["text"] = " ".join(ln["text"] for ln in sorted(lines, key=lambda ln: ln["lineIndex"])) or r.get("text")
        elif cls == "text":
            node["paragraphs"] = _paragraphs(lines) or ([r["text"]] if r.get("text") else [])
        elif cls == "list":
            node["items"] = [ln["text"] for ln in sorted(lines, key=lambda ln: ln["lineIndex"])]
        elif cls == "table":
            node["table"] = table_cells(lines)
        elif cls == "figure":
            node["asset"] = {"url": crop_url.format(region_id=r["id"]), "mediaType": "image/png"}
            node["metadata"] = {
                "width": round(b["xMax"] - b["xMin"], 1),
                "height": round(b["yMax"] - b["yMin"], 1),
                "areaRatio": round(
                    (b["xMax"] - b["xMin"])
                    * (b["yMax"] - b["yMin"])
                    / max(1.0, page["dimensions"]["width"] * page["dimensions"]["height"]),
                    4,
                ),
                "embeddedText": [ln["text"] for ln in lines],
            }
        nodes.append(node)
    return nodes


def layoutlm_tokens(page: dict) -> list[dict]:
    """Words + 0-1000 normalised boxes (LayoutLM input format), tagged with their layout region class."""
    w, h = page["dimensions"]["width"], page["dimensions"]["height"]
    cls_by_region = {r["id"]: r["className"] for r in page.get("regions", [])}
    out = []
    for ln in page.get("lines", []):
        x0, y0, x1, y1 = _bbox_of_quad(ln["quad"])
        text = ln["text"]
        n = max(1, len(text))
        pos = 0
        for word in text.split():
            start = text.index(word, pos)
            end = start + len(word)
            pos = end
            wx0 = x0 + (x1 - x0) * start / n
            wx1 = x0 + (x1 - x0) * end / n
            out.append(
                {
                    "text": word,
                    "bbox": [
                        int(max(0, min(1000, 1000 * wx0 / w))),
                        int(max(0, min(1000, 1000 * y0 / h))),
                        int(max(0, min(1000, 1000 * wx1 / w))),
                        int(max(0, min(1000, 1000 * y1 / h))),
                    ],
                    "layoutClass": cls_by_region.get(ln.get("regionId"), "other"),
                    "approx": True,
                }
            )
    return out
