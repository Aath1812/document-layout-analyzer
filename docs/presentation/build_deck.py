"""Build docs/presentation/Project_Technical_Architecture.pptx.

    python docs/presentation/build_deck.py

Renders the diagrams with matplotlib (300 DPI, transparent PNG) into a temporary directory, builds a 16:9
Slate Dark deck with python-pptx, runs layout checks (bounds, overlaps, text fit, bullet budget) and deletes
the temporary PNGs. Facts on the slides come from the repository (README, docs/, ci.yml, compose, code).
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402
from PIL import ImageFont  # noqa: E402
from pptx import Presentation  # noqa: E402
from pptx.chart.data import CategoryChartData  # noqa: E402
from pptx.dml.color import RGBColor  # noqa: E402
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION  # noqa: E402
from pptx.enum.shapes import MSO_SHAPE  # noqa: E402
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN  # noqa: E402
from pptx.oxml.ns import qn  # noqa: E402
from pptx.util import Emu, Inches, Pt  # noqa: E402
from lxml import etree  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / "Project_Technical_Architecture.pptx"

# ---------------------------------------------------------------- theme
BG, CARD, BORDER = "0F172A", "1E293B", "334155"
TEXT, MUTED, HL = "F8FAFC", "94A3B8", "38BDF8"
OK_GREEN, WARN = "34D399", "FBBF24"
SANS, MONO = "Calibri", "Consolas"
TITLE_PT, HEAD_PT, BODY_PT, CODE_PT, SMALL_PT = 26, 15, 13, 10.5, 10

SW, SH = 13.333, 7.5
MX = 0.6  # side margin
CW = SW - 2 * MX  # content width
TOP, BOTTOM = 1.45, 6.85  # content band
GAP = 0.25
TOTAL_SLIDES = 14


def rgb(h: str) -> RGBColor:
    return RGBColor.from_string(h)


def hexc(h: str) -> str:
    return "#" + h


# ---------------------------------------------------------------- text metrics (for fit checks)
_FONT_FILES = {
    (SANS, False): "calibri.ttf",
    (SANS, True): "calibrib.ttf",
    (MONO, False): "consola.ttf",
    (MONO, True): "consolab.ttf",
}
_font_cache: dict = {}


def _font(face: str, bold: bool, size: float):
    key = (face, bold, size)
    if key not in _font_cache:
        path = Path("C:/Windows/Fonts") / _FONT_FILES[(face, bold)]
        _font_cache[key] = ImageFont.truetype(str(path), int(round(size * 10)))  # 10x for precision
    return _font_cache[key]


def text_width_in(s: str, face: str, bold: bool, size: float) -> float:
    return _font(face, bold, size).getlength(s) / 10 / 72


def wrapped_lines(s: str, width_in: float, face: str, bold: bool, size: float) -> int:
    total = 0
    for raw in s.split("\n"):
        words, line, n = raw.split(" "), "", 1
        for w in words:
            trial = f"{line} {w}".strip()
            if text_width_in(trial, face, bold, size) <= width_in:
                line = trial
            else:
                if text_width_in(w, face, bold, size) > width_in:
                    raise ValueError(f"word too wide for box: {w!r}")
                n += 1
                line = w
        total += n
    return total


# ---------------------------------------------------------------- layout bookkeeping
@dataclass
class Item:
    name: str
    x: float
    y: float
    w: float
    h: float
    container: bool = False
    need_h: float = 0.0  # estimated text height


@dataclass
class SlideLog:
    index: int
    items: list[Item] = field(default_factory=list)
    bullets: list[str] = field(default_factory=list)


LOGS: list[SlideLog] = []


def log_item(name, x, y, w, h, container=False, need_h=0.0):
    LOGS[-1].items.append(Item(name, x, y, w, h, container, need_h))


# ---------------------------------------------------------------- pptx primitives
def new_slide(prs, kicker: str | None, title: str | None):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = rgb(BG)
    LOGS.append(SlideLog(len(prs.slides)))
    if kicker:
        text(s, kicker, MX, 0.38, CW, 0.24, size=11, color=HL, bold=True, name="kicker")
    if title:
        text(s, title, MX, 0.64, CW, 0.6, size=TITLE_PT, bold=True, name="title")
    n = len(prs.slides)
    text(s, "Document Layout Analyzer · Technical Architecture", MX, 7.02, 6.5, 0.3,
         size=SMALL_PT, color=MUTED, name="footer")
    text(s, f"{n} / {TOTAL_SLIDES}", SW - MX - 1.2, 7.02, 1.2, 0.3, size=SMALL_PT, color=MUTED,
         align=PP_ALIGN.RIGHT, name="pageno")
    return s


def _frame(tf, margin=(0.0, 0.0, 0.0, 0.0), anchor=MSO_ANCHOR.TOP):
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.margin_left, tf.margin_top, tf.margin_right, tf.margin_bottom = (Inches(m) for m in margin)
    tf.vertical_anchor = anchor


def _run(p, s, size, color, bold=False, face=SANS, italic=False):
    r = p.add_run()
    r.text = s
    f = r.font
    f.name, f.size, f.bold, f.italic = face, Pt(size), bold, italic
    f.color.rgb = rgb(color)
    return r


def text(slide, s, x, y, w, h, *, size=BODY_PT, color=TEXT, bold=False, face=SANS, align=PP_ALIGN.LEFT,
         anchor=MSO_ANCHOR.TOP, name="text", italic=False, line_spacing=None):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tb.name = name
    _frame(tb.text_frame, anchor=anchor)
    for i, para in enumerate(s.split("\n")):
        p = tb.text_frame.paragraphs[0] if i == 0 else tb.text_frame.add_paragraph()
        p.alignment = align
        if line_spacing:
            p.line_spacing = line_spacing
        _run(p, para, size, color, bold, face, italic)
    lines = wrapped_lines(s, w, face, bold, size)
    log_item(name, x, y, w, h, need_h=lines * size * (line_spacing or 1.2) / 72)
    return tb


def card(slide, x, y, w, h, header: str | None = None, *, fill=CARD, line=BORDER, name="card", accent=False):
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shp.name = name
    shp.adjustments[0] = min(0.12 / min(w, h), 0.5)
    shp.fill.solid()
    shp.fill.fore_color.rgb = rgb(fill)
    shp.line.color.rgb = rgb(HL if accent else line)
    shp.line.width = Pt(1.25 if accent else 1)
    shp.shadow.inherit = False
    shp.text_frame.text = ""
    log_item(name, x, y, w, h, container=True)
    if header:
        text(slide, header, x + 0.25, y + 0.2, w - 0.5, 0.32, size=HEAD_PT, bold=True, name=f"{name}-header")
    return shp


def _bullet_ppr(p, indent_in=0.24):
    pPr = p._p.get_or_add_pPr()
    pPr.set("marL", str(Inches(indent_in)))
    pPr.set("indent", str(-Inches(indent_in)))
    for tag in ("a:buNone", "a:buChar", "a:buAutoNum", "a:buClr", "a:buFont"):
        for el in pPr.findall(qn(tag)):
            pPr.remove(el)
    buClr = etree.SubElement(pPr, qn("a:buClr"))
    etree.SubElement(buClr, qn("a:srgbClr")).set("val", HL)
    etree.SubElement(pPr, qn("a:buFont")).set("typeface", "Arial")
    etree.SubElement(pPr, qn("a:buChar")).set("char", "•")


def bullets(slide, items: list[str], x, y, w, h, *, size=BODY_PT, color=TEXT, name="bullets", gap_pt=8):
    LOGS[-1].bullets.extend(items)
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tb.name = name
    _frame(tb.text_frame)
    need = 0.0
    for i, it in enumerate(items):
        p = tb.text_frame.paragraphs[0] if i == 0 else tb.text_frame.add_paragraph()
        _bullet_ppr(p)
        p.space_after = Pt(gap_pt)
        # "Label: rest" renders the label bold
        if ": " in it and it.index(": ") < 28:
            head, rest = it.split(": ", 1)
            _run(p, head + ": ", size, HL, True)
            _run(p, rest, size, color)
        else:
            _run(p, it, size, color)
        need += wrapped_lines(it, w - 0.24, SANS, False, size) * size * 1.2 / 72 + gap_pt / 72
    log_item(name, x, y, w, h, need_h=need)
    return tb


def code_box(slide, code: str, x, y, w, h, name="code"):
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shp.name = name
    shp.adjustments[0] = min(0.08 / min(w, h), 0.5)
    shp.fill.solid()
    shp.fill.fore_color.rgb = rgb(BG)
    shp.line.color.rgb = rgb(BORDER)
    shp.line.width = Pt(1)
    shp.shadow.inherit = False
    tf = shp.text_frame
    _frame(tf, margin=(0.18, 0.14, 0.18, 0.14))
    lines = code.split("\n")
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.line_spacing = 1.0
        p.alignment = PP_ALIGN.LEFT
        # comments in muted colour
        if "#" in ln and not ln.lstrip().startswith(("#!",)):
            code_part, comment = ln.split("#", 1)
            _run(p, code_part, CODE_PT, TEXT, face=MONO)
            _run(p, "#" + comment, CODE_PT, MUTED, face=MONO)
        else:
            _run(p, ln if ln else " ", CODE_PT, TEXT, face=MONO)
    widest = max(text_width_in(ln, MONO, False, CODE_PT) for ln in lines)
    if widest > w - 0.36:
        raise ValueError(f"code line too wide in {name}: {widest:.2f} > {w - 0.36:.2f}")
    log_item(name, x, y, w, h, container=True)
    log_item(name + "-text", x + 0.18, y + 0.14, w - 0.36, h - 0.28,
             need_h=len(lines) * CODE_PT * 1.2 / 72)
    return shp


def _cell_border(cell, color=BORDER, sides=("B",), width_pt=0.75):
    tcPr = cell._tc.get_or_add_tcPr()
    for side in ("L", "R", "T", "B"):
        tag = qn(f"a:ln{side}")
        for el in tcPr.findall(tag):
            tcPr.remove(el)
        ln = etree.SubElement(tcPr, tag)
        if side in sides:
            ln.set("w", str(Pt(width_pt)))
            sf = etree.SubElement(ln, qn("a:solidFill"))
            etree.SubElement(sf, qn("a:srgbClr")).set("val", color)
        else:
            ln.set("w", "0")
            etree.SubElement(ln, qn("a:noFill"))
    # schema order: lnL, lnR, lnT, lnB must precede fill
    fills = [el for el in tcPr if el.tag in (qn("a:solidFill"), qn("a:noFill"))]
    for f in fills:
        tcPr.remove(f)
        tcPr.append(f)


def table(slide, rows: list[list[str]], x, y, w, col_w: list[float], *, mono_cols=(), size=BODY_PT,
          name="table", row_pad=0.08, head_color=HL, fill_h: float | None = None):
    assert abs(sum(col_w) - w) < 0.01, (name, sum(col_w), w)
    n_rows, n_cols = len(rows), len(rows[0])
    text_h = []
    for r_i, row in enumerate(rows):
        hmax = 0.0
        for c_i, val in enumerate(row):
            face = MONO if c_i in mono_cols and r_i > 0 else SANS
            sz = CODE_PT if face == MONO else (size if r_i else 11)
            bold = r_i == 0
            # 0.3in slack: PowerPoint wraps a little earlier than the font metrics suggest
            lines = wrapped_lines(val, col_w[c_i] - 0.3, face, bold, sz)
            hmax = max(hmax, lines * sz * 1.2 / 72)
        text_h.append(hmax)
    if fill_h is not None:  # spread rows to use the available height, within reason
        row_pad = min(max(row_pad, (fill_h - sum(text_h)) / (2 * n_rows)), 0.2)
    heights = [h + 2 * row_pad for h in text_h]
    total_h = sum(heights)
    gt = slide.shapes.add_table(n_rows, n_cols, Inches(x), Inches(y), Inches(w), Inches(total_h))
    gt.name = name
    tbl = gt.table
    tblPr = tbl._tbl.tblPr
    tblPr.set("firstRow", "0")
    tblPr.set("bandRow", "0")
    style = tblPr.find(qn("a:tableStyleId"))
    if style is None:
        style = etree.SubElement(tblPr, qn("a:tableStyleId"))
    style.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"  # No Style, No Grid
    for c_i, cw in enumerate(col_w):
        tbl.columns[c_i].width = Inches(cw)
    for r_i, row in enumerate(rows):
        tbl.rows[r_i].height = Inches(heights[r_i])
        for c_i, val in enumerate(row):
            cell = tbl.cell(r_i, c_i)
            cell.fill.background()
            cell.margin_left = cell.margin_right = Inches(0.1)
            cell.margin_top = cell.margin_bottom = Inches(row_pad)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            if r_i == 0:
                _run(p, val.upper(), 11, head_color, True)
            else:
                face = MONO if c_i in mono_cols else SANS
                _run(p, val, CODE_PT if face == MONO else size, HL if c_i in mono_cols else TEXT,
                     face=face, bold=False)
            _cell_border(cell, sides=("B",), color=HL if r_i == 0 else BORDER,
                         width_pt=1.0 if r_i == 0 else 0.75)
    log_item(name, x, y, w, total_h, need_h=total_h)
    return total_h


def picture(slide, path: Path, x, y, w, h, name="diagram"):
    pic = slide.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w), Inches(h))
    pic.name = name
    log_item(name, x, y, w, h)
    return pic


def notes(slide, s: str):
    slide.notes_slide.notes_text_frame.text = s.strip()


# ---------------------------------------------------------------- matplotlib diagram kit
class Diagram:
    """Figure sized exactly to its slot on the slide, so 1 axis unit = 1 inch and font pt = slide pt."""

    def __init__(self, w: float, h: float):
        self.w, self.h = w, h
        self.fig = plt.figure(figsize=(w, h), dpi=300)
        self.ax = self.fig.add_axes((0, 0, 1, 1))
        self.ax.set_xlim(0, w)
        self.ax.set_ylim(0, h)
        self.ax.axis("off")
        self.fig.patch.set_alpha(0)
        self.ax.patch.set_alpha(0)

    def region(self, x, y, w, h, label):
        self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.12",
                                         fc=hexc(HL), alpha=0.05, ec="none"))
        self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.12",
                                         fc="none", ec=hexc(BORDER), lw=1.2, ls=(0, (4, 3))))
        self.ax.text(x + 0.15, y + h - 0.12, label, ha="left", va="top", fontsize=9, color=hexc(MUTED),
                     family=SANS, weight="bold")

    def box(self, x, y, w, h, title, sub=None, *, accent=False, title_pt=11, sub_pt=9, mono=False,
            fill=CARD, title_color=TEXT, align="center", lines=None):
        self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.08",
                                         fc=hexc(fill), ec=hexc(HL if accent else BORDER),
                                         lw=1.6 if accent else 1.1))
        fam = MONO if mono else SANS
        if lines is not None:  # table-like box: header + list of lines
            self.ax.text(x + 0.12, y + h - 0.12, title, ha="left", va="top", fontsize=title_pt,
                         color=hexc(HL if accent else TEXT), family=MONO, weight="bold")
            self._check(title, w - 0.24, MONO, True, title_pt)
            for i, ln in enumerate(lines):
                self.ax.text(x + 0.12, y + h - 0.42 - i * 0.19, ln, ha="left", va="top", fontsize=sub_pt,
                             color=hexc(MUTED), family=MONO)
                self._check(ln, w - 0.24, MONO, False, sub_pt)
            return Box(x, y, w, h)
        cx = x + w / 2 if align == "center" else x + 0.14
        if sub:
            self.ax.text(cx, y + h / 2 + 0.03, title, ha=align, va="bottom", fontsize=title_pt,
                         color=hexc(title_color), family=fam, weight="bold")
            self.ax.text(cx, y + h / 2 - 0.03, sub, ha=align, va="top", fontsize=sub_pt, color=hexc(MUTED),
                         family=SANS, linespacing=1.25)
            for ln in sub.split("\n"):
                self._check(ln, w - 0.2, SANS, False, sub_pt)
        else:
            self.ax.text(cx, y + h / 2, title, ha=align, va="center", fontsize=title_pt,
                         color=hexc(title_color), family=fam, weight="bold")
        for ln in title.split("\n"):
            self._check(ln, w - 0.2, fam, True, title_pt)
        return Box(x, y, w, h)

    @staticmethod
    def _check(s, width, face, bold, size):
        if text_width_in(s, face, bold, size) > width:
            raise ValueError(f"diagram label too wide: {s!r} ({text_width_in(s, face, bold, size):.2f} > {width:.2f})")

    def arrow(self, p1, p2, *, color=None, dashed=False, label=None, label_pos=0.5, label_dx=0.0,
              label_dy=0.12, rad=0.0, label_ha="center"):
        c = hexc(color or MUTED)
        self.ax.add_patch(FancyArrowPatch(p1, p2, arrowstyle="-|>", mutation_scale=11, lw=1.3, color=c,
                                          ls=(0, (4, 3)) if dashed else "-", shrinkA=0, shrinkB=0,
                                          connectionstyle=f"arc3,rad={rad}"))
        if label:
            lx = p1[0] + (p2[0] - p1[0]) * label_pos + label_dx
            ly = p1[1] + (p2[1] - p1[1]) * label_pos + label_dy
            self.ax.text(lx, ly, label, ha=label_ha, va="center", fontsize=8.5, color=hexc(MUTED),
                         family=SANS, bbox=dict(boxstyle="round,pad=0.15", fc=hexc(BG), ec="none"))

    def path(self, pts, *, color=None, dashed=False, label=None, label_at=None):
        c = hexc(color or MUTED)
        xs, ys = zip(*pts[:-1])
        self.ax.plot(list(xs) + [pts[-2][0]], list(ys) + [pts[-2][1]], color=c, lw=1.3,
                     ls=(0, (4, 3)) if dashed else "-", solid_capstyle="butt")
        self.ax.add_patch(FancyArrowPatch(pts[-2], pts[-1], arrowstyle="-|>", mutation_scale=11, lw=1.3,
                                          color=c, ls=(0, (4, 3)) if dashed else "-", shrinkA=0, shrinkB=0))
        if label and label_at:
            self.ax.text(*label_at, label, ha="center", va="center", fontsize=8.5, color=hexc(MUTED),
                         family=SANS, bbox=dict(boxstyle="round,pad=0.15", fc=hexc(BG), ec="none"))

    def note(self, x, y, s, *, size=8.5, color=MUTED, ha="left", bold=False):
        self.ax.text(x, y, s, ha=ha, va="center", fontsize=size, color=hexc(color), family=SANS,
                     weight="bold" if bold else "normal")

    def save(self, path: Path) -> Path:
        self.fig.savefig(path, dpi=300, transparent=True)
        plt.close(self.fig)
        return path


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def l(self):  # noqa: E743
        return (self.x, self.y + self.h / 2)

    @property
    def r(self):
        return (self.x + self.w, self.y + self.h / 2)

    @property
    def t(self):
        return (self.x + self.w / 2, self.y + self.h)

    @property
    def b(self):
        return (self.x + self.w / 2, self.y)

    def at(self, side: str, frac: float):
        if side in "tb":
            return (self.x + self.w * frac, self.y + (self.h if side == "t" else 0))
        return (self.x + (0 if side == "l" else self.w), self.y + self.h * frac)


# ---------------------------------------------------------------- diagrams
def diagram_system(path: Path, W=8.0, H=5.1) -> Path:
    d = Diagram(W, H)
    d.region(1.75, 3.2, W - 1.8, 1.8, "edge network")
    d.region(1.75, 0.15, W - 1.8, 2.15, "internal network · no internet egress")
    browser = d.box(0.05, 3.5, 1.45, 1.0, "Browser", "React SPA\nJWT bearer")
    caddy = d.box(1.95, 3.5, 1.8, 1.0, "Caddy", "TLS · HSTS · CSP\n(public deploy)")
    nginx = d.box(4.0, 3.5, 1.8, 1.0, "nginx :8080", "static UI\n/api reverse proxy")
    api = d.box(6.05, 3.5, 1.85, 1.0, "FastAPI api", "/api/v1 · 29 routes\nedge + internal", accent=True)
    worker = d.box(1.95, 0.75, 1.8, 1.1, "Worker × N", "YOLOv8-seg · RapidOCR\nweights mounted ro",
                   accent=True)
    pg = d.box(4.0, 0.75, 1.8, 1.1, "PostgreSQL 16", "metadata · job queue\nSKIP LOCKED")
    s3 = d.box(6.05, 0.75, 1.85, 1.1, "S3 · RustFS", "originals · masks\nredacted PDFs")
    d.arrow(browser.r, caddy.l, label="HTTPS", label_dy=0.14)
    d.arrow(caddy.r, nginx.l)
    d.arrow(nginx.r, api.l, label="/api", label_dy=0.14)
    d.arrow(api.at("b", 0.3), pg.at("t", 0.75), label="SQL", label_pos=0.45, label_dx=-0.3, label_dy=0.0)
    d.arrow(api.at("b", 0.7), s3.at("t", 0.7), label="S3 API", label_pos=0.45, label_dx=0.3)
    d.arrow(worker.r, pg.l)
    d.note((worker.x + worker.w + pg.x) / 2, worker.y + worker.h + 0.14, "claim jobs", ha="center")
    d.path([worker.at("b", 0.5), (worker.b[0], 0.42), (s3.b[0], 0.42), s3.at("b", 0.5)],
           label="pages · masks · outputs", label_at=((pg.x + pg.w / 2), 0.42))
    d.note(0.08, 2.0, "Single-node dev:", bold=True)
    d.note(0.08, 1.75, "SQLite + local disk,")
    d.note(0.08, 1.52, "worker in-process")
    return d.save(path)


def diagram_stack(path: Path, W=CW, H=3.9) -> Path:
    d = Diagram(W, H)
    layers = [
        ("Frontend", ["React 18.3", "React Router 6", "Axios 1.7", "Tailwind 3.4", "Vite 5.4 · TS 5.6"]),
        ("API", ["FastAPI", "Pydantic v2", "PyJWT · bcrypt", "prometheus-client", "Uvicorn"]),
        ("ML pipeline", ["Ultralytics YOLOv8", "RapidOCR", "ONNX Runtime", "OpenCV · NumPy", "PyMuPDF · Poppler"]),
        ("Persistence", ["SQLAlchemy 2", "Alembic", "psycopg 3", "boto3", "Presidio (optional)"]),
        ("Infrastructure", ["PostgreSQL 16", "RustFS (S3)", "Docker Compose", "nginx", "Caddy"]),
    ]
    row_h, gap = 0.56, 0.2
    label_w, chip_gap = 1.75, 0.16
    chip_w = (W - 0.05 - label_w - 0.35 - 4 * chip_gap) / 5  # 0.05in keeps the last border unclipped
    for i, (layer, chips) in enumerate(layers):
        y = H - 0.05 - (i + 1) * row_h - i * gap
        d.box(0.0, y, label_w, row_h, layer, accent=True, title_pt=11, title_color=HL)
        for j, c in enumerate(chips):
            d.box(label_w + 0.35 + j * (chip_w + chip_gap), y, chip_w, row_h, c, title_pt=10.5)
        if i < len(layers) - 1:
            d.arrow((label_w / 2, y), (label_w / 2, y - gap), color=HL)
    return d.save(path)


def diagram_flow(path: Path, W=CW, H=3.2) -> Path:
    d = Diagram(W, H)
    bw, gap = 2.05, (W - 0.05 - 5 * 2.05) / 4
    top_y, bot_y, bh = 1.85, 0.25, 1.0
    d.note(0.0, H - 0.12, "API · synchronous request", bold=True, color=HL)
    d.note(0.0, bot_y + bh + 0.22, "Worker · asynchronous jobs", bold=True, color=HL)
    top = [
        ("1 · Upload", "POST /documents\nmultipart, OPERATOR"),
        ("2 · Authorize", "JWT decode\nrole rank check"),
        ("3 · Validate", "magic bytes · ≤ 50 MB\n≤ 100 pages"),
        ("4 · Persist", "original → S3\nrow → UPLOADED"),
        ("5 · Enqueue", "POST /analyze → 202\nSEGMENTATION job"),
    ]
    bottom = [
        ("10 · View", "UI polls /jobs/{id}\ncanvas overlay"),
        ("9 · Store", "masked text · HMAC\nredacted PDF → S3"),
        ("8 · PII + redact", "checksums · labels\nmask / blur / fill"),
        ("7 · OCR job", "RapidOCR per region\nword-level boxes"),
        ("6 · Segment", "SKIP LOCKED claim\nrender · YOLOv8-seg"),
    ]
    tb, bb = [], []
    for i, (t, s) in enumerate(top):
        tb.append(d.box(i * (bw + gap), top_y, bw, bh, t, s, title_pt=10.5, sub_pt=8.5, accent=i == 4))
    for i, (t, s) in enumerate(bottom):
        bb.append(d.box(i * (bw + gap), bot_y, bw, bh, t, s, title_pt=10.5, sub_pt=8.5, accent=i == 0))
    for a, b in zip(tb, tb[1:]):
        d.arrow(a.r, b.l)
    for a, b in zip(bb[1:], bb):
        d.arrow(a.l, b.r)
    d.arrow(tb[-1].b, bb[-1].t, color=HL, label="jobs table", label_dx=0.45, label_dy=0.0)
    return d.save(path)


def diagram_states(path: Path, W=7.4, H=5.2) -> Path:
    d = Diagram(W, H)
    bw, bh = 1.85, 0.72
    xs = [0.05, 2.78, 5.5]
    ys = {"top": 4.1, "mid": 2.4, "bot": 0.7}
    up = d.box(xs[0], ys["mid"], bw, bh, "UPLOADED", mono=True, title_pt=10.5)
    q = d.box(xs[1], ys["mid"], bw, bh, "QUEUED", mono=True, title_pt=10.5)
    pr = d.box(xs[2], ys["mid"], bw, bh, "PROCESSING", mono=True, title_pt=10.5, accent=True)
    fa = d.box(xs[2], ys["top"], bw, bh, "FAILED", mono=True, title_pt=10.5, title_color=WARN)
    rt = d.box(xs[1], ys["top"], bw, bh, "RETRY", mono=True, title_pt=10.5, title_color=WARN)
    co = d.box(xs[2], ys["bot"], bw, bh, "COMPLETED", mono=True, title_pt=10.5)
    op = d.box(xs[1], ys["bot"], bw, bh, "OCR_PENDING", mono=True, title_pt=10.5)
    oc = d.box(xs[0], ys["bot"], bw, bh, "OCR_COMPLETED", mono=True, title_pt=10.5, title_color=OK_GREEN)
    d.arrow(up.r, q.l, label="segment /\nanalyze", label_dy=0.32)
    d.arrow(q.r, pr.l, label="worker\nclaims", label_dy=0.32)
    d.arrow(pr.t, fa.b, color=WARN, label="error", label_dx=0.38, label_dy=0.0)
    d.arrow(fa.l, rt.r, color=WARN, label="attempt < 3", label_dy=0.2)
    d.arrow(rt.b, q.t, color=WARN, label="re-queue", label_dx=0.45, label_dy=0.0)
    d.arrow(pr.b, co.t, color=OK_GREEN, label="masks stored", label_dx=0.6, label_dy=0.0)
    d.arrow(co.l, op.r, label="OCR job", label_dy=0.2)
    d.arrow(op.l, oc.r, label="text · PII ·\nredaction", label_dy=0.32)
    d.note(xs[2] + bw / 2, ys["top"] + bh + 0.22, "terminal after max_attempts", ha="center", color=WARN)
    d.note(xs[0], ys["top"] + bh / 2 + 0.14, "Stale heartbeat:", bold=True)
    d.note(xs[0], ys["top"] + bh / 2 - 0.12, "re-queued by a 30 s scan")
    return d.save(path)


def diagram_er(path: Path, W=8.2, H=5.3) -> Path:
    d = Diagram(W, H)
    bw, bh = 1.82, 1.08
    col = [0.02, 2.14, 4.26, 6.36]
    row = [4.1, 2.2, 0.15]
    T = {}

    def t(key, c, r, cols, accent=False):
        T[key] = d.box(col[c], row[r], bw, bh, key, lines=cols, title_pt=9.5, sub_pt=8, accent=accent)

    t("users", 0, 0, ["id · email", "password_hash", "role"])
    t("documents", 1, 0, ["uploaded_by FK", "status · doc_type", "sha256_hash"], accent=True)
    t("pages", 2, 0, ["document_id FK", "page_number", "storage_key"])
    t("models", 3, 0, ["name · version", "sha256 · metrics", "manifest JSONB"])
    t("job_attempts", 0, 1, ["job_id FK", "attempt_number", "status · error"])
    t("jobs", 1, 1, ["document_id FK", "job_type · status", "attempts · heartbeat"])
    t("inference_runs", 2, 1, ["document_id FK", "model_id FK", "job_id FK"], accent=True)
    t("pii_entities", 3, 1, ["entity_type", "masked_value", "value_hash (HMAC)"])
    t("ocr_results", 0, 2, ["region_id FK", "engine", "text_content"])
    t("regions", 1, 2, ["class_name · bbox", "polygon", "mask_storage_key"])
    t("text_lines", 2, 2, ["region_id FK", "line_index · text", "quad · has_pii"])
    a = d.arrow
    a(T["users"].r, T["documents"].l)
    a(T["documents"].r, T["pages"].l)
    a(T["models"].b, T["inference_runs"].at("t", 0.85))
    a(T["documents"].b, T["jobs"].t)
    a(T["jobs"].l, T["job_attempts"].r)
    a(T["jobs"].r, T["inference_runs"].l)
    a(T["inference_runs"].r, T["pii_entities"].l)
    a(T["inference_runs"].b, T["text_lines"].t)
    a(T["inference_runs"].at("b", 0.1), T["regions"].at("t", 0.9))
    a(T["regions"].l, T["ocr_results"].r)
    a(T["regions"].r, T["text_lines"].l)
    d.note(W - 0.02, 1.62, "arrows point parent → child (FK)", ha="right")
    d.note(W - 0.02, 1.38, "pages also parent regions, lines, PII", ha="right")
    return d.save(path)


def diagram_ci(path: Path, W=CW, H=3.2) -> Path:
    d = Diagram(W, H)
    d.region(0.0, 0.05, 9.0, H - 0.1, "GitHub Actions · .github/workflows/ci.yml")
    d.region(9.25, 0.05, W - 9.27, H - 0.1, "Release · scripted from a workstation")
    jh, jg = 0.66, 0.2
    ys = [0.3 + 2 * (jh + jg), 0.3 + (jh + jg), 0.3]
    mid = 0.3 + (3 * jh + 2 * jg) / 2
    trig = d.box(0.2, mid - 0.5, 1.75, 1.0, "Trigger", "push to main · PR\nworkflow_dispatch")
    jobs = [
        d.box(2.45, ys[0], 2.3, jh, "lint", "Ruff · Black · Bandit", title_pt=10.5, sub_pt=8.5),
        d.box(2.45, ys[1], 2.3, jh, "backend-tests", "pytest · CPU torch", title_pt=10.5, sub_pt=8.5),
        d.box(2.45, ys[2], 2.3, jh, "frontend", "ESLint · Vite build", title_pt=10.5, sub_pt=8.5),
    ]
    images = d.box(5.25, mid - 0.5, 1.6, 1.0, "images", "docker build\nbackend · frontend", accent=True)
    trivy = d.box(7.2, mid - 0.5, 1.6, 1.0, "Trivy scan", "CRITICAL · HIGH\nreport only (pinned)")
    for j in jobs:
        d.arrow(trig.r, j.l)
        d.arrow(j.r, images.l)
    d.note(images.x + images.w / 2, images.y + images.h + 0.2, "needs: all 3", ha="center")
    d.note(trivy.x + trivy.w / 2, trivy.y - 0.2, "green main → release", ha="center", color=HL)
    d.arrow(images.r, trivy.l)
    rx, rw = 9.45, W - 9.45 - 0.2
    rel = [
        d.box(rx, ys[0], rw, jh, "make check", "same gates + weights mIoU ≥ 0.75", title_pt=10.5, sub_pt=8.5),
        d.box(rx, ys[1], rw, jh, "deploy.sh --update", "rsync code + weights · rebuild", title_pt=10.5,
              sub_pt=8.5),
        d.box(rx, ys[2], rw, jh, "Vultr VM", "compose + Caddy HTTPS", title_pt=10.5, sub_pt=8.5, accent=True),
    ]
    d.arrow(rel[0].b, rel[1].t)
    d.arrow(rel[1].b, rel[2].t)
    d.arrow(trivy.r, rel[0].l, dashed=True, color=HL)
    return d.save(path)


# ---------------------------------------------------------------- slides
def build(tmp: Path) -> Presentation:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(SW), Inches(SH)
    img = {
        "system": diagram_system(tmp / "system_architecture.png"),
        "stack": diagram_stack(tmp / "tech_stack.png"),
        "flow": diagram_flow(tmp / "data_flow.png"),
        "states": diagram_states(tmp / "state_machine.png"),
        "er": diagram_er(tmp / "er_diagram.png"),
        "ci": diagram_ci(tmp / "ci_cd_pipeline.png"),
    }

    # 1 ── cover
    s = new_slide(prs, None, None)
    text(s, "TECHNICAL ARCHITECTURE DECK · NOVEMBER 2026", MX, 1.35, CW, 0.3, size=11, color=HL, bold=True,
         name="kicker")
    text(s, "Document Layout Analyzer", MX, 1.7, CW, 0.55, size=TITLE_PT, bold=True, name="title")
    text(s, "Layout segmentation → region-anchored OCR → sensitive-data detection → redaction,\n"
            "for legal and enterprise documents and Indian government ID cards.",
         MX, 2.35, 9.5, 0.75, color=MUTED, name="subtitle")
    stats = [("0.816", "mIoU on official PubLayNet validation (target ≥ 0.75)"),
             ("101 ms", "per page on CPU with YOLOv8n-seg"),
             ("29", "REST routes under /api/v1 with JWT + RBAC"),
             ("4", "GitHub Actions jobs gate every push and PR")]
    sw = (CW - 3 * GAP) / 4
    for i, (num, lab) in enumerate(stats):
        x = MX + i * (sw + GAP)
        card(s, x, 3.55, sw, 1.95, name=f"stat{i}")
        text(s, num, x + 0.25, 3.75, sw - 0.5, 0.6, size=32, bold=True, color=HL, name=f"stat{i}-num")
        text(s, lab, x + 0.25, 4.45, sw - 0.5, 0.9, color=MUTED, name=f"stat{i}-lab")
    text(s, "Repository  github.com/Aath1812/document-layout-analyzer", MX, 5.95, 8.0, 0.3, size=BODY_PT,
         color=MUTED, name="repo")
    text(s, "Live demo  https://64-176-145-121.sslip.io", MX, 6.3, 8.0, 0.3, size=BODY_PT, color=MUTED,
         name="demo")
    notes(s, """
Purpose of the deck: a single technical walkthrough of the repository for engineers and reviewers.

Headline numbers, all from the repository:
- mIoU 0.816 is the served configuration (YOLOv8n-seg, 40 epochs on a Colab T4, plus a list-class score gain of 1.6),
  measured on PubLayNet validation shard 0 (1,406 pages, 16,023 instances). Without the gain it is 0.807. Source: docs/evaluation.md,
  data/evaluation/*.json.
- 101 ms/page is the CPU latency recorded in the evaluation for the base model (p95 166 ms).
- 29 routes across 8 routers in backend/app/api/v1.
- CI: .github/workflows/ci.yml has lint, backend-tests, frontend, then images (needs all three).

Spec note: the original specification names Detectron2 Mask R-CNN. ADR-005 records the owner's decision to serve YOLOv8-seg,
which is also an instance-segmentation model. Mask R-CNN is roadmap work (slide 14).
""")

    # 2 ── overview
    s = new_slide(prs, "01 · OVERVIEW", "From raw scans to structured, redacted layout data")
    stages = [("01", "Layout", "YOLOv8-seg boxes, pixel masks, reading order"),
              ("02", "OCR", "RapidOCR per region, word-level boxes"),
              ("03", "Doc type", "Aadhaar, PAN, Passport, Legal, Financial…"),
              ("04", "Sensitive data", "Checksum-validated IDs, names, addresses"),
              ("05", "Redaction", "Masked text, blur, pixelate or fill")]
    pw = (CW - 4 * GAP) / 5
    for i, (n, h, b) in enumerate(stages):
        x = MX + i * (pw + GAP)
        card(s, x, TOP, pw, 2.05, name=f"stage{i}", accent=i == 0)
        text(s, n, x + 0.25, TOP + 0.2, 1.0, 0.3, size=BODY_PT, bold=True, color=HL, name=f"stage{i}-n")
        text(s, h, x + 0.25, TOP + 0.55, pw - 0.5, 0.32, size=HEAD_PT, bold=True, name=f"stage{i}-h")
        text(s, b, x + 0.25, TOP + 0.95, pw - 0.5, 0.95, color=MUTED, name=f"stage{i}-b")
    y2 = TOP + 2.05 + GAP
    lw = 7.2
    card(s, MX, y2, lw, BOTTOM - y2, "Why it exists", name="why")
    bullets(s, ["Turns PDFs and scans into regions, text and masked entities",
                "Targets legal documents and Indian government ID cards",
                "Raw sensitive values are never stored or returned",
                "Same codebase runs single-node or with scaled worker pools"],
            MX + 0.25, y2 + 0.7, lw - 0.5, BOTTOM - y2 - 0.85, name="why-bullets", gap_pt=18)
    rx = MX + lw + GAP
    rw = CW - lw - GAP
    card(s, rx, y2, rw, BOTTOM - y2, "Role hierarchy (RBAC)", name="roles")
    table(s, [["Role", "Can"], ["VIEWER", "Read documents, jobs, models"], ["OPERATOR", "Upload, analyze, retry jobs"],
              ["ML_ENGINEER", "Sync and promote models"], ["ADMIN", "Manage users and everything"]],
          rx + 0.25, y2 + 0.62, rw - 0.5, [1.55, rw - 0.5 - 1.55], mono_cols=(0,), name="roles-table",
          row_pad=0.04, fill_h=BOTTOM - y2 - 0.85)
    notes(s, """
The five stages run inside the worker:
1. Layout: YOLOv8n-seg fine-tuned on PubLayNet; classes text/title/list/table/figure; per-class score gain applied to the raw head
   before NMS (DLA_YOLO_CLASS_GAIN); reading order computed per page.
2. OCR: RapidOCR (PaddleOCR PP-OCR models on ONNX Runtime). ocrMode=region (default) OCRs each region crop, then a residual pass;
   ocrMode=page runs one pass and assigns each line to the region covering >= 50% of it.
3. Doc type: keyword + structural scoring into AADHAAR, PAN, PASSPORT, VOTER_ID, DRIVING_LICENSE, LEGAL, FINANCIAL, GENERAL.
   ID types switch on face and QR redaction automatically.
4. Sensitive data: Verhoeff (Aadhaar), Luhn (cards), GSTIN mod-36, PAN structure, passport+MRZ, EPIC, DL, IFSC, phone, email, DOB...
   plus label->value rules (Name / Father's name / Address / DOB) and optional Presidio NER. A checksum failure is kept only with
   context words, because over-redaction beats a leak.
5. Redaction: masked_text keeps the last 4 characters of identifiers; blur, pixelate or solid fill on word boxes; redacted PDFs are
   re-rasterised so no hidden text layer survives.

RBAC: ROLE_RANK in backend/app/core/security.py is VIEWER 0 < OPERATOR 1 < ML_ENGINEER 2 < ADMIN 3. Each route uses
Depends(require("<ROLE>")) and higher roles inherit lower permissions.
""")

    # 3 ── system architecture
    s = new_slide(prs, "02 · CORE ARCHITECTURE", "System architecture: five containers, two networks")
    picture(s, img["system"], MX, TOP + 0.1, 8.0, 5.1, name="system-diagram")
    rx, rw = MX + 8.0 + 0.3, CW - 8.0 - 0.3
    card(s, rx, TOP, rw, BOTTOM - TOP, "Design highlights", name="sys-card")
    bullets(s, ["Isolation: worker, database and storage have no internet egress",
                "ADR-003: PostgreSQL holds metadata; S3 holds every binary artefact",
                "Scale-out: add workers with DLA_WORKER_REPLICAS; queue stays safe",
                "Hardening: containers run read-only, non-root, no-new-privileges"],
            rx + 0.25, TOP + 0.65, rw - 0.5, BOTTOM - TOP - 0.85, name="sys-bullets", gap_pt=22)
    notes(s, """
docker-compose.yml defines postgres (16-alpine), s3 (RustFS, digest-pinned; MinIO stopped publishing free images in 2025),
api (backend/Dockerfile), worker (inference/Dockerfile.gpu, TORCH_VARIANT cpu|cuda) and frontend (nginx).

Networks: `edge` (frontend, api) and `internal` with `internal: true`, so no route to the internet. The worker renders and parses
untrusted uploads, which is why it only sits on `internal`. The API binds 127.0.0.1:8000 on the host; public traffic goes through nginx.
In the public deployment, deploy/docker-compose.prod.yml adds Caddy in front for automatic TLS, HSTS and CSP.

Weights: ./models/weights is mounted read-only into both api and worker. GPU: docker-compose.gpu.yml overlays CUDA.
Dev mode: SQLite + local disk storage, with the worker embedded in the API process (DLA_RUN_WORKER_IN_PROCESS=true).
Migrations: Alembic runs at startup under a PostgreSQL advisory lock, so several replicas can boot at once.
""")

    # 4 ── folder structure
    s = new_slide(prs, "03 · REPOSITORY", "Repository and folder structure")
    lw = 5.55
    card(s, MX, TOP, lw, BOTTOM - TOP, "Annotated directory tree", name="tree-card")
    tree = """document-layout-analyzer/
├─ .github/workflows/ci.yml  # 4-job CI
├─ backend/
│  ├─ app/
│  │  ├─ api/v1/     # 8 routers, 29 routes
│  │  ├─ core/       # config, JWT, metrics
│  │  ├─ database/   # ORM, 11 tables
│  │  ├─ pipeline/   # layout, OCR, PII
│  │  ├─ services/   # queue, jobs, docs
│  │  ├─ storage/    # S3 or local disk
│  │  ├─ main.py     # FastAPI entry point
│  │  └─ worker.py   # job worker entry
│  ├─ migrations/    # Alembic schema
│  └─ tests/         # unit + API tests
├─ inference/        # train, eval, GPU image
├─ frontend/src/     # React + Tailwind UI
├─ deploy/           # Caddy, Vultr, backups
├─ docs/             # architecture, ADRs
├─ models/weights/   # .pt + JSON manifest
├─ notebooks/        # Colab training
├─ scripts/          # weights gate, synth
├─ docker-compose.yml  # 5-service stack
└─ Makefile          # make check gates"""
    code_box(s, tree, MX + 0.25, TOP + 0.65, lw - 0.5, BOTTOM - TOP - 0.85, name="tree")
    rx, rw = MX + lw + GAP, CW - lw - GAP
    card(s, rx, TOP, rw, BOTTOM - TOP, "Module responsibility matrix", name="matrix-card")
    tw = rw - 0.5
    table(s, [["Module", "Responsibility", "Key file"],
              ["api/v1", "HTTP contracts, auth, RBAC checks", "router.py"],
              ["services", "Queue claim, retries, job orchestration", "queue.py"],
              ["pipeline", "Layout → OCR → PII → redaction", "orchestrator.py"],
              ["database", "ORM models, sessions, migrations", "base.py"],
              ["storage", "Object keys, S3 or disk backend", "s3.py"],
              ["inference", "Dataset prep, training, evaluation", "evaluate.py"],
              ["frontend", "Viewer, dashboard, model registry UI", "App.tsx"]],
          rx + 0.25, TOP + 0.62, tw, [1.25, tw - 1.25 - 1.6, 1.6], mono_cols=(0, 2), name="matrix",
          row_pad=0.06, fill_h=BOTTOM - TOP - 0.85)
    notes(s, """
Entry points: backend/app/main.py (uvicorn app.main:app), backend/app/worker.py (python -m app.worker),
inference/app/worker.py (GPU worker image), frontend/src/main.tsx.

Configuration: backend/app/core/config.py reads DLA_* environment variables (pydantic-settings); .env.example documents them;
inference/configs/*.yaml hold training and production inference settings; pyproject.toml configures Ruff, Black and Bandit.

pipeline/ detail: interfaces.py (spec section 9.1 contract), layout/yolo.py, ocr.py, pii/ (checksums, recognizers, doc_classifier,
masking, engine), redaction.py, render.py, structure.py (tables to cell grids, figures to crops, LayoutLM tokens).

Not shown: data/ (raw/processed/evaluation outputs, git-ignored payloads), samples/, tests/performance/bench_api.py,
infrastructure/ (empty placeholders). Weights are not committed; models/README.md explains where to put them.
""")

    # 5 ── backend layering
    s = new_slide(prs, "04 · BACKEND MODULES", "Backend layering: thin routers, explicit services, pluggable engines")
    lw = 6.9
    layers = [("api/v1 · HTTP layer", "Pydantic camelCase contracts; Depends(require(role)) on every route"),
              ("services · orchestration", "Upload validation, job creation, SKIP LOCKED queue, retries"),
              ("pipeline · ML stages", "Layout engine, OCR, PII engine, redaction, structure export"),
              ("database + storage · persistence", "SQLAlchemy 2 models, Alembic, S3 / local object keys")]
    lh = (BOTTOM - TOP - 3 * 0.2) / 4
    for i, (h, b) in enumerate(layers):
        y = TOP + i * (lh + 0.2)
        card(s, MX, y, lw, lh, name=f"layer{i}", accent=i == 2)
        text(s, h, MX + 0.25, y + 0.18, lw - 0.5, 0.32, size=HEAD_PT, bold=True, name=f"layer{i}-h")
        text(s, b, MX + 0.25, y + 0.6, lw - 0.5, 0.45, color=MUTED, name=f"layer{i}-b")
    rx, rw = MX + lw + GAP, CW - lw - GAP
    card(s, rx, TOP, rw, BOTTOM - TOP, "pipeline/interfaces.py · spec §9.1", name="iface-card")
    code_box(s, """@dataclass
class RegionPrediction:
    class_id: int
    class_name: str     # text|title|list|...
    confidence: float
    bbox: BoundingBox
    mask_matrix: np.ndarray  # H x W bool

class LayoutSegmentationModel(ABC):
    def load_model(self, weights_path: str,
                   config_path: str) -> None
    def predict_page(self, page_image
        ) -> Sequence[RegionPrediction]

class OCRExtractor(ABC):
    def extract_text(self, cropped_region
        ) -> str""", rx + 0.25, TOP + 0.65, rw - 0.5, BOTTOM - TOP - 0.85, name="iface")
    notes(s, """
Dependency direction is strictly downward: routers call services; services call the pipeline, database and storage; the pipeline
knows nothing about HTTP.

interfaces.py implements the low-level design contract exactly. YOLOv8SegmentationModel and PaddleOCRExtractor are the concrete
implementations (backend/app/pipeline/interfaces.py lines ~100-140). A future Mask R-CNN engine only has to implement
LayoutSegmentationModel; see docs/future-mask-rcnn.md section 6 for the integration points.

services/analysis.py: run_job dispatches on job_type; run_segmentation renders pages, predicts regions, stores one binary mask PNG
per region at masks/{doc}/{run}/page-n/region-k.png; run_ocr_job reads those regions, runs OCR + PII + redaction.
A missing-weights error raises ModelUnavailable and fails fast instead of burning retries.
""")

    # 6 ── tech stack
    s = new_slide(prs, "05 · TECH STACK", "Tech stack and dependency graph")
    picture(s, img["stack"], MX, TOP, CW, 3.9, name="stack-diagram")
    y3 = TOP + 3.9 + 0.2
    facts = [("Pinned frontend", "Exact versions in package.json; CI installs with npm ci."),
             ("Torch per build", "CPU or CUDA wheel chosen by a Docker build arg."),
             ("Pip-only OCR", "PaddleOCR models on ONNX Runtime, no system binaries.")]
    fw = (CW - 2 * GAP) / 3
    for i, (h, b) in enumerate(facts):
        x = MX + i * (fw + GAP)
        card(s, x, y3, fw, BOTTOM - y3, name=f"fact{i}")
        text(s, h, x + 0.25, y3 + 0.17, fw - 0.5, 0.32, size=HEAD_PT, bold=True, name=f"fact{i}-h")
        text(s, b, x + 0.25, y3 + 0.55, fw - 0.5, 0.6, color=MUTED, name=f"fact{i}-b")
    notes(s, """
Arrows on the left show the dependency direction: each layer depends on the one below.

backend/requirements.txt: fastapi>=0.115, uvicorn[standard], pydantic>=2.7, pydantic-settings, pyjwt, bcrypt, prometheus-client,
sqlalchemy>=2.0.30, alembic, psycopg[binary]>=3.1, boto3, pymupdf, opencv-python-headless, numpy, pillow, ultralytics>=8.3,
rapidocr>=2.0, onnxruntime>=1.18. Torch is installed separately (CPU index in CI; CUDA wheel in the GPU image).
Presidio is optional and only adds NER PERSON/LOCATION when installed.

frontend/package.json: react 18.3.1, react-dom 18.3.1, react-router-dom 6.26.2, axios 1.7.7; dev: vite 5.4.8, typescript 5.6.2,
tailwindcss 3.4.13, eslint 9.14.0, typescript-eslint 8.13.0.

Edge case: CI uninstalls opencv-python and force-installs opencv-python-headless, because ultralytics pulls the GUI build, which
needs libGL on the runner.
""")

    # 7 ── execution flow
    s = new_slide(prs, "06 · EXECUTION FLOW", "Core execution flow and request lifecycle")
    picture(s, img["flow"], MX, TOP, CW, 3.2, name="flow-diagram")
    y3 = TOP + 3.2 + 0.25
    lw = 6.6
    card(s, MX, y3, lw, BOTTOM - y3, "Lifecycle rules", name="life-card")
    bullets(s, ["The API never renders pages; workers do, without egress",
                "Analyze queues SEGMENTATION, which queues OCR on completion",
                "Each job records stage, progress, heartbeat and an attempt log"],
            MX + 0.25, y3 + 0.62, lw - 0.5, BOTTOM - y3 - 0.75, name="life-bullets", gap_pt=6)
    rx, rw = MX + lw + GAP, CW - lw - GAP
    card(s, rx, y3, rw, BOTTOM - y3, "Analyze request", name="req-card")
    code_box(s, """POST /api/v1/documents/{id}/analyze
{"engine": "yolo", "ocrMode": "region",
 "redact": true, "redactionStyle": "masked_text"}
202 {"jobId", "status": "QUEUED", "pollUrl"}""",
             rx + 0.25, y3 + 0.6, rw - 0.5, BOTTOM - y3 - 0.75, name="req")
    notes(s, """
Step detail:
1-2. POST /documents (multipart). JWT bearer decoded in core/security.py; OPERATOR or higher required.
3. Validation by magic bytes, not by extension: a spoofed type returns 415; more than 50 MB or 100 pages returns 413.
4. The original goes to S3 under a document-scoped key; the documents row records sha256_hash, media type and status UPLOADED.
5. POST /analyze returns 202 with a JobAccepted body {jobId, status, documentId, pollUrl}. /segment and /ocr exist separately;
   /ocr returns 409 if the document was never segmented.
6. A worker claims the job (FOR UPDATE SKIP LOCKED), renders pages with Poppler pdftoppm / OpenCV, runs YOLOv8-seg and writes
   regions plus one mask PNG per region.
7-8. The chained OCR job runs RapidOCR per region, classifies the document type, detects sensitive data and redacts.
9. Only masked values and HMAC hashes are persisted (DLA_STORE_RAW_TEXT=false); redacted page images and PDF go to S3.
10. The React viewer polls GET /jobs/{id}, then loads /pages/{n}/regions and /pages/{n}/image?variant=original|redacted.
Analyze options also include confidence, entityTypes, redactFaces and redactQr.
""")

    # 8 ── queue + states
    s = new_slide(prs, "07 · STATE MANAGEMENT", "Async job queue and document state machine")
    picture(s, img["states"], MX, TOP + 0.1, 7.4, 5.2, name="states-diagram")
    rx, rw = MX + 7.4 + 0.35, CW - 7.4 - 0.35
    card(s, rx, TOP, rw, BOTTOM - TOP, "Queue guarantees (ADR-004)", name="queue-card")
    bullets(s, ["Exactly-once claim: row locks skip jobs other workers hold",
                "Crash safety: stale heartbeats are re-queued automatically",
                "Bounded retries: three attempts, each logged in job_attempts"],
            rx + 0.25, TOP + 0.62, rw - 0.5, 2.2, name="queue-bullets", gap_pt=14)
    code_box(s, """select(Job)
  .where(Job.status == "QUEUED")
  .order_by(Job.priority, Job.queued_at)
  .with_for_update(skip_locked=True)
  .limit(1)""", rx + 0.25, TOP + 3.0, rw - 0.5, 1.4, name="claim")
    text(s, "services/queue.py · claim_next()", rx + 0.25, TOP + 4.55, rw - 0.5, 0.3, size=SMALL_PT,
         color=MUTED, name="claim-cap")
    notes(s, """
The jobs table carries only the spec's two job types, SEGMENTATION and OCR.

claim_next on PostgreSQL: SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1, then status=PROCESSING, worker_id, started_at,
heartbeat_at and attempts+1. On SQLite (dev) it uses a compare-and-set UPDATE ... WHERE status='QUEUED' and checks rowcount,
so two in-process threads cannot both win.

Recovery: on start a worker re-queues its own orphans (same hostname prefix). Every 30 s each worker runs reclaim_stale for jobs
whose heartbeat expired. A failed attempt writes a job_attempts row flagged RETRY and the document shows RETRY until max_attempts
(default 3) is reached, then FAILED is terminal. Missing weights (ModelUnavailable) fail immediately without retries.
POST /jobs/{id}/retry lets an OPERATOR re-run a failed job manually.
Metrics: JOBS counter, QUEUE_WAIT_SECONDS histogram, GPU_VRAM gauge (core/metrics.py), exposed at /api/v1/metrics.
""")

    # 9 ── database schema
    s = new_slide(prs, "08 · DATA MODEL", "Database schema: eleven tables, privacy-first storage")
    picture(s, img["er"], MX, TOP + 0.05, 8.2, 5.3, name="er-diagram")
    rx, rw = MX + 8.2 + 0.3, CW - 8.2 - 0.3
    card(s, rx, TOP, rw, BOTTOM - TOP, "Persistence rules", name="db-card")
    bullets(s, ["Keys: native UUIDs, REAL coordinates, JSONB metrics and options",
                "Privacy: PII stored only as masked value plus HMAC",
                "Lineage: every run pins an immutable model version",
                "Cascade: deleting a document removes all derived rows"],
            rx + 0.25, TOP + 0.65, rw - 0.5, BOTTOM - TOP - 0.85, name="db-bullets", gap_pt=22)
    notes(s, """
Source: backend/app/database/base.py and backend/migrations/versions/0001_initial_schema.py.

Tables: users, documents, pages, jobs, job_attempts, models, inference_runs, regions, ocr_results, text_lines, pii_entities.
Foreign keys: documents.uploaded_by -> users (NOT NULL); pages, jobs, inference_runs -> documents (ON DELETE CASCADE);
job_attempts -> jobs; inference_runs.model_id -> models (NOT NULL); inference_runs.job_id -> jobs (SET NULL);
regions -> inference_runs + pages; ocr_results -> regions; text_lines and pii_entities -> inference_runs + pages, optional region.

Spec DDL types on PostgreSQL: UUID keys defaulting to uuid_generate_v4(), REAL coordinates, JSONB, CHAR(64) hashes.
SQLite is used for local development. regions.mask_storage_key points into S3; documents.latest_run_id gives the current view.
models stores name@sha256[:12] versions, framework, metrics and the evaluation manifest. Run `alembic check` before a deploy
to catch drift between the ORM and migrations.
""")

    # 10 ── API surface
    s = new_slide(prs, "09 · API SURFACE", "API surface and external integrations")
    lw = 7.6
    card(s, MX, TOP, lw, BOTTOM - TOP, "Core endpoints · /api/v1 · JWT bearer", name="api-card")
    tw = lw - 0.5
    table(s, [["Method", "Path", "Purpose"],
              ["POST", "/auth/login", "Email and password → JWT"],
              ["POST", "/documents", "Upload → 201 + UUID"],
              ["POST", "/documents/{id}/analyze", "Full pipeline → 202 job"],
              ["GET", "/jobs/{id}", "Status, stage, attempt log"],
              ["GET", "/documents/{id}/pages/{n}/regions", "Regions, OCR lines, entities"],
              ["GET", "/documents/{id}/redacted.pdf", "Re-rasterised redacted PDF"],
              ["GET", "/documents/{id}/export", "Full JSON with LayoutLM tokens"],
              ["GET", "/models · /stats · /metrics", "Registry, dashboard, Prometheus"]],
          MX + 0.25, TOP + 0.62, tw, [0.95, 3.5, tw - 0.95 - 3.5], mono_cols=(0, 1), name="api-table",
          row_pad=0.055, fill_h=BOTTOM - TOP - 0.85)
    rx, rw = MX + lw + GAP, CW - lw - GAP
    card(s, rx, TOP, rw, BOTTOM - TOP, "External integrations", name="ext-card")
    tw = rw - 0.5
    table(s, [["Service", "Used for"],
              ["S3 API", "RustFS in compose; AWS S3 by env"],
              ["PubLayNet", "Training and evaluation data"],
              ["Colab T4", "40-epoch YOLOv8-seg training"],
              ["Presidio", "Optional PERSON / LOCATION NER"],
              ["Prometheus", "Scrapes /api/v1/metrics"],
              ["Vultr", "Public VM; sslip.io TLS host"]],
          rx + 0.25, TOP + 0.62, tw, [1.35, tw - 1.35], mono_cols=(), name="ext-table", row_pad=0.075,
          fill_h=BOTTOM - TOP - 0.85)
    notes(s, """
Full route list (README): /auth/login; /documents (POST, GET); /documents/{id}; /documents/{id}/analyze, /segment, /ocr;
/documents/{id}/regions/{rid}/mask and /crop; /jobs/{id} and POST /jobs/{id}/retry; /documents/{id}/pages/{n}/regions;
/documents/{id}/pages/{n}/image?variant=original|redacted; /documents/{id}/redacted.pdf; /documents/{id}/export;
/models, POST /models/sync, PATCH /models/{id}; /stats?days=14; /ready and /metrics. OpenAPI docs at /api/docs.

Status codes worth knowing: 201 upload, 202 job accepted, 409 OCR before segmentation, 413 too large / too many pages,
415 spoofed media type. Responses are Pydantic camelCase; the region payload follows spec section 8.2 (bbox.xMin...yMax).

Export adds per page: structure (title -> text, list -> items, table -> row x column grid, figure -> crop PNG asset taken from the
redacted page) and layoutlmTokens with 0-1000 normalised boxes.
S3: set DLA_S3_ENDPOINT_URL empty for AWS S3. Presidio is not in requirements.txt and is detected at runtime.
""")

    # 11 ── ML lifecycle
    s = new_slide(prs, "10 · ML PIPELINE", "Model training, evaluation and registry")
    lw = 7.2
    stats = [("0.816", "mIoU, served model"), ("0.864", "mask AP50"), ("101 ms", "per page, CPU")]
    sw = (lw - 2 * GAP) / 3
    for i, (num, lab) in enumerate(stats):
        x = MX + i * (sw + GAP)
        card(s, x, TOP, sw, 1.3, name=f"mstat{i}", accent=i == 0)
        text(s, num, x + 0.25, TOP + 0.15, sw - 0.5, 0.55, size=28, bold=True, color=HL, name=f"mstat{i}-n")
        text(s, lab, x + 0.25, TOP + 0.78, sw - 0.5, 0.35, color=MUTED, name=f"mstat{i}-l")
    cy = TOP + 1.3 + GAP
    card(s, MX, cy, lw, BOTTOM - cy, "Per-class pixel IoU · PubLayNet val shard 0", name="chart-card")
    cd = CategoryChartData()
    cd.categories = ["text", "title", "list", "table", "figure"]
    cd.add_series("IoU", (0.946, 0.861, 0.618, 0.861, 0.793))
    gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(MX + 0.25), Inches(cy + 0.6),
                            Inches(lw - 0.5), Inches(BOTTOM - cy - 0.75), cd)
    gf.name = "iou-chart"
    log_item("iou-chart", MX + 0.25, cy + 0.6, lw - 0.5, BOTTOM - cy - 0.75)
    ch = gf.chart
    ch.has_legend = False
    ch.has_title = False
    ch.font.name, ch.font.size = SANS, Pt(11)
    ch.font.color.rgb = rgb(MUTED)
    plot = ch.plots[0]
    plot.gap_width = 70
    plot.has_data_labels = True
    dl = plot.data_labels
    dl.number_format, dl.number_format_is_linked = "0.000", False
    dl.position = XL_LABEL_POSITION.OUTSIDE_END
    dl.font.size, dl.font.color.rgb, dl.font.bold = Pt(11), rgb(TEXT), True
    ser = plot.series[0]
    ser.format.fill.solid()
    ser.format.fill.fore_color.rgb = rgb(HL)
    pt = ser.points[2]
    pt.format.fill.solid()
    pt.format.fill.fore_color.rgb = rgb(WARN)
    va = ch.value_axis
    va.minimum_scale, va.maximum_scale, va.major_unit = 0, 1.0, 0.25
    va.has_major_gridlines = True
    va.major_gridlines.format.line.color.rgb = rgb(BORDER)
    va.format.line.fill.background()
    va.tick_labels.font.size = Pt(10)
    va.tick_labels.number_format, va.tick_labels.number_format_is_linked = "0.00", False
    ca = ch.category_axis
    ca.format.line.color.rgb = rgb(BORDER)
    ca.tick_labels.font.size = Pt(11)
    rx, rw = MX + lw + GAP, CW - lw - GAP
    card(s, rx, TOP, rw, BOTTOM - TOP, "Training → serving lifecycle", name="life2-card")
    tw = rw - 0.5
    table(s, [["Step", "What happens"],
              ["Convert", "PubLayNet parquet → YOLO-seg + COCO, list ×3"],
              ["Train", "YOLOv8n-seg, 40 epochs, Colab T4"],
              ["Calibrate", "list score gain 1.6 on val shard 1"],
              ["Evaluate", "mIoU + COCO AP on val shard 0"],
              ["Gate", "verify_weights: SHA-256, mIoU ≥ 0.75"],
              ["Register", "models row name@sha256, metrics JSON"]],
          rx + 0.25, TOP + 0.62, tw, [1.25, tw - 1.25], name="ml-table", row_pad=0.075,
          fill_h=BOTTOM - TOP - 0.85)
    notes(s, """
Source: docs/evaluation.md and data/evaluation/yolo_yolov8_publaynet_seg_a8d192030bfa_gain_list1.6.json.
Protocol: pixel IoU per class summed over the split (score >= 0.35); AP via pycocotools COCOeval at IoU 0.50:0.95, maxDets 100.
Served model (gain 1.6): mIoU 0.8158; per-class IoU text 0.946, title 0.861, list 0.618, table 0.861, figure 0.793;
mask AP 0.701 / AP50 0.864 / AP75 0.742; box AP 0.735. Base model without gain: mIoU 0.807, list IoU 0.576.

Why list is weak: it is only 1.2% of PubLayNet instances. Oversampling (list x3) and the score gain on the raw head before NMS lift it
without retraining. The gain was calibrated on shard 1 so shard 0 stays a clean test set.

Latency: 101 ms/page mean on CPU in the base evaluation (p95 166 ms). The gain evaluation JSON records higher numbers
(mean 242 ms) because it ran on a different, busier CPU; the deck uses the docs/evaluation.md figure.
Training took 0.58 h on one T4 (ADR-005). Notebook: notebooks/train_layout_models.ipynb.
""")

    # 12 ── CI/CD
    s = new_slide(prs, "11 · CI/CD", "GitHub workflows, CI/CD and deployment pipeline")
    picture(s, img["ci"], MX, TOP, CW, 3.2, name="ci-diagram")
    y3 = TOP + 3.2 + 0.25
    lw = 6.6
    card(s, MX, y3, lw, BOTTOM - y3, "Pipeline rules", name="ci-card")
    bullets(s, ["Three gate jobs run in parallel on every push and PR",
                "Weights gate stays local; trained weights never enter git",
                "Deploys are one scripted command: deploy.sh --update"],
            MX + 0.25, y3 + 0.62, lw - 0.5, BOTTOM - y3 - 0.75, name="ci-bullets", gap_pt=6)
    rx, rw = MX + lw + GAP, CW - lw - GAP
    card(s, rx, y3, rw, BOTTOM - y3, "ci.yml essentials", name="yml-card")
    code_box(s, """permissions: { contents: read }
concurrency: { group: ci-${{ github.ref }},
               cancel-in-progress: true }
images: { needs: [lint, backend-tests, frontend] }""",
             rx + 0.25, y3 + 0.6, rw - 0.5, BOTTOM - y3 - 0.75, name="yml")
    notes(s, """
.github/workflows/ci.yml, triggered on push to main, pull_request and workflow_dispatch:
- lint: Python 3.11; ruff check, black --check (24.10.0), bandit -c pyproject.toml over backend/app and inference.
- backend-tests: apt libgl1, libglib2.0-0, poppler-utils; CPU torch from the PyTorch index; requirements-dev; swaps in
  opencv-python-headless; pytest -q in backend/ (33 test functions across unit and API suites).
- frontend: Node 20, npm ci, npm run lint, npm run build.
- images: needs all three; builds dla-backend:ci and dla-frontend:ci; scans both with aquasecurity/trivy-action pinned to the
  v0.36.0 commit SHA (CRITICAL,HIGH, ignore-unfixed, exit-code 0 = report only).

Release: `make check` runs the same gates locally plus scripts/verify_weights.py --gate 0.75 --require yolov8_publaynet_seg.pt.
deploy/vultr/deploy.sh provisions a vc2-4c-8gb VM (Mumbai), firewall 22/80/443, uploads code and weights and starts compose with the
prod overlay. --update ships new code/weights/.env, --status reports, --destroy removes the server. Nightly pg_dump backups are
kept 14 days (deploy/backup.sh). The weights gate is not in CI because weights are not stored in the repository (ADR-006).
""")

    # 13 ── security + testing
    s = new_slide(prs, "12 · SECURITY & TESTING", "Security controls and testing strategy")
    lw = (CW - GAP) / 2
    card(s, MX, TOP, lw, BOTTOM - TOP, "Security controls", name="sec-card")
    tw = lw - 0.5
    table(s, [["Layer", "Control"],
              ["Identity", "JWT bearer, bcrypt hashes, 4-level RBAC"],
              ["Uploads", "Magic-byte check, 50 MB and 100 pages"],
              ["Data", "Masked values + HMAC; re-rasterised PDFs"],
              ["Network", "No-egress internal net; ports 22/80/443"],
              ["Runtime", "Non-root UID 10001, read-only root FS"],
              ["Edge", "Caddy TLS with HSTS and CSP"],
              ["Supply", "Bandit, Trivy, digest-pinned images"]],
          MX + 0.25, TOP + 0.62, tw, [1.3, tw - 1.3], name="sec-table", row_pad=0.08,
          fill_h=BOTTOM - TOP - 0.85)
    rx = MX + lw + GAP
    card(s, rx, TOP, lw, BOTTOM - TOP, "Testing strategy", name="test-card")
    table(s, [["Layer", "Tool", "Scope"],
              ["Unit", "pytest · 23", "Checksums, PII, IoU / AP"],
              ["API", "pytest · 10", "Upload → analyze, auth"],
              ["Static", "Ruff, Black", "Lint and formatting"],
              ["Security", "Bandit", "Python security lint"],
              ["Frontend", "ESLint, tsc", "Lint and type-checked build"],
              ["Model", "verify_weights", "SHA-256 + mIoU ≥ 0.75"],
              ["Load", "bench_api.py", "p95 API latency"]],
          rx + 0.25, TOP + 0.62, tw, [1.25, 1.75, tw - 3.0], mono_cols=(), name="test-table", row_pad=0.08,
          fill_h=BOTTOM - TOP - 0.85)
    notes(s, """
Privacy by design: raw sensitive values are never persisted or returned (DLA_STORE_RAW_TEXT=false); the DB stores masked values
and HMAC hashes, and region/line text is stored masked. Redacted PDFs are re-rasterised so no hidden text layer can leak.
Identifiers keep the last 4 characters (XXXX XXXX 1234); names, addresses and DOB are fully masked; emails keep the domain.
Visual redaction uses the recogniser's word boxes with sub-word interpolation and padding so edge characters cannot survive.

Containers: read_only: true, tmpfs /tmp, security_opt no-new-privileges, non-root UID 10001. Secrets come from .env (never committed;
compose fails fast with :? if DLA_JWT_SECRET or the bootstrap admin password is missing). The Vultr script generates secrets.

Tests (backend/tests): unit/test_eval_metrics.py (5), test_layout_and_render.py (6), test_pii.py (6),
test_structure_interfaces.py (6); api/test_api.py (10). Performance: tests/performance/bench_api.py measures p95 latency against
a running stack. Gap: Trivy runs report-only, and tests/e2e and tests/integration are still placeholders (roadmap).
""")

    # 14 ── roadmap
    s = new_slide(prs, "13 · ROADMAP", "Future roadmap: a second engine and stricter gates")
    ms = [("Now", "Shipped", "YOLOv8-seg served, CI live, Vultr deploy", True),
          ("M1", "Train", "Detectron2 Mask R-CNN passes the same gates", False),
          ("M2", "Engine", "engine=maskrcnn works end to end in the UI", False),
          ("M3", "Ensemble", "Fusion engine cross-checks both models' regions", False),
          ("M4", "Deploy", "Detectron2 in the worker image; GPU latency gate", False),
          ("M5", "CI gates", "Weights gate in CI, staging smoke test", False)]
    mw = (CW - 5 * 0.2) / 6
    line_y = TOP + 0.35
    ln = s.shapes.add_connector(1, Inches(MX + mw / 2), Inches(line_y), Inches(MX + CW - mw / 2), Inches(line_y))
    ln.line.color.rgb = rgb(BORDER)
    ln.line.width = Pt(2)
    ln.name = "timeline"
    for i, (tag, h, b, done) in enumerate(ms):
        x = MX + i * (mw + 0.2)
        dot = s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x + mw / 2 - 0.13), Inches(line_y - 0.13), Inches(0.26),
                                 Inches(0.26))
        dot.name = f"dot{i}"
        dot.fill.solid()
        dot.fill.fore_color.rgb = rgb(OK_GREEN if done else HL)
        dot.line.color.rgb = rgb(BG)
        dot.line.width = Pt(2)
        dot.shadow.inherit = False
        cy = line_y + 0.4
        card(s, x, cy, mw, 2.05, name=f"ms{i}", accent=done)
        text(s, tag, x + 0.2, cy + 0.18, mw - 0.4, 0.3, size=BODY_PT, bold=True, color=OK_GREEN if done else HL,
             name=f"ms{i}-tag")
        text(s, h, x + 0.2, cy + 0.5, mw - 0.4, 0.32, size=HEAD_PT, bold=True, name=f"ms{i}-h")
        text(s, b, x + 0.2, cy + 0.95, mw - 0.4, 0.95, color=MUTED, name=f"ms{i}-b")
    by = line_y + 0.4 + 2.05 + 0.35
    card(s, MX, by, CW, BOTTOM - by, "Principles for what comes next", name="next-card")
    bullets(s, ["YOLOv8-seg stays the default; Mask R-CNN joins alongside it",
                "Every engine clears the same mIoU, AP and latency gates",
                "M5 closes the gaps: branch protection, enforcing Trivy, e2e tests"],
            MX + 0.25, by + 0.62, CW - 0.5, BOTTOM - by - 0.75, name="next-bullets", gap_pt=14)
    notes(s, """
Source: docs/future-mask-rcnn.md section 8 (phases) and ADR-005/ADR-006. No Mask R-CNN code exists in the repository today.

M1 Train & evaluate: Detectron2 config (ResNet-50 FPN, anchor ratios 0.25-4 for wide titles and tall columns), training script,
notebook cell, first checkpoint plus manifest; done when it passes the gates on val shard 0.
M2 Engine: MaskRCNNLayoutEngine implementing LayoutSegmentationModel, registry entry, config, API literal engine=maskrcnn, unit tests.
M3 Ensemble: engine=ensemble fuses both models; fusion weights calibrated on val shard 1; inspector shows a fusion row;
ensemble mIoU and list IoU documented in docs/evaluation.md.
M4 Worker image & deploy: Detectron2 in inference/Dockerfile.gpu, weights shipped by deploy.sh; latency gate on GPU.
M5 GitHub integration (repository and CI already done early): verify_weights gate in CI, staging smoke test, branch protection,
PR template, CONTRIBUTING.md. Additional hardening suggested by this review: make Trivy enforcing (exit-code 1) and fill
tests/e2e and tests/integration.
""")
    return prs


# ---------------------------------------------------------------- checks
def check() -> list[str]:
    problems = []
    for log in LOGS:
        tag = f"slide {log.index}"
        if len(log.bullets) > 4:
            problems.append(f"{tag}: {len(log.bullets)} bullets (> 4)")
        for b in log.bullets:
            if len(b.split()) > 12:
                problems.append(f"{tag}: bullet over 12 words: {b!r}")
        for it in log.items:
            if it.x < 0.5 - 1e-6 or it.y < 0.3 - 1e-6 or it.x + it.w > SW - 0.5 + 1e-6 or it.y + it.h > SH - 0.15:
                problems.append(f"{tag}: {it.name} outside safe area")
            if it.need_h > it.h + 1e-3:
                problems.append(f"{tag}: {it.name} text needs {it.need_h:.2f}in > box {it.h:.2f}in")
        content = [i for i in log.items if not i.container]
        for a_i, a in enumerate(content):
            for b in content[a_i + 1:]:
                ox = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
                oy = min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
                if ox > 0.01 and oy > 0.01:
                    problems.append(f"{tag}: {a.name} overlaps {b.name}")
        # every content item must sit fully inside a container or fully outside all containers
        for c in content:
            for k in (i for i in log.items if i.container):
                ox = min(c.x + c.w, k.x + k.w) - max(c.x, k.x)
                oy = min(c.y + c.h, k.y + k.h) - max(c.y, k.y)
                inside = (c.x >= k.x - 1e-3 and c.y >= k.y - 1e-3 and c.x + c.w <= k.x + k.w + 1e-3
                          and c.y + c.h <= k.y + k.h + 1e-3)
                if ox > 0.01 and oy > 0.01 and not inside:
                    problems.append(f"{tag}: {c.name} straddles {k.name}")
        conts = [i for i in log.items if i.container and not i.name.endswith(("tree", "iface", "req", "claim", "yml"))]
        for a_i, a in enumerate(conts):
            for b in conts[a_i + 1:]:
                ox = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
                oy = min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
                if ox > 0.01 and oy > 0.01:
                    problems.append(f"{tag}: card {a.name} overlaps card {b.name}")
    return problems


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="dla_deck_"))
    try:
        prs = build(tmp)
        assert len(prs.slides) == TOTAL_SLIDES, len(prs.slides)
        problems = check()
        if problems:
            print("Layout check FAILED:")
            print("\n".join(f"  - {p}" for p in problems))
            return 1
        prs.save(OUT)
        print(f"Wrote {OUT} ({len(prs.slides)} slides); layout checks passed")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        print(f"Removed temporary diagrams in {tmp}")


if __name__ == "__main__":
    sys.exit(main())
