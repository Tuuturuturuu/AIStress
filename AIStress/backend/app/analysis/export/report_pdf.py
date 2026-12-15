"""PDF analysis report (CU 6.3), drawn with ReportLab.

``to_pdf(report)`` turns a ``ReportData`` (``report_data.py``) into the bytes of
an A4 PDF. The document is a list of blocks ("flowables": paragraphs, tables,
charts) that ReportLab lays out page by page. The sections, in order:

1. cover: evaluation, models, date, mode, items, "Synthetic data" banner;
2. scores by dimension: grouped bar chart with 95% CIs + table, with a green
   "Best" mark on the clear best model of each dimension (2+ models);
3. best model by use context (CU 7.4, 2+ models only);
4. key findings per model, then model-vs-model findings;
5. strengths and weaknesses;
6. harmful compliance per test (SEG-02 and SEG-04, never pooled);
7. one page per dimension: its score, its tests and its 3 core metrics;
8. validity notes;
9. methodology appendix.

Every page but the cover has a header; every page has a footer with the page
number ("Page 3 of 14"). Charts use ``reportlab.graphics`` only. There is no
overall score (contract §20).

The font is Bitstream Vera, which ships inside ReportLab, so the PDF looks the
same on any server. ``_clean`` replaces the few characters it cannot draw.
"""

from __future__ import annotations

import io
import os
import unicodedata
from collections.abc import Sequence
from typing import Any
from xml.sax.saxutils import escape

import reportlab
from reportlab.graphics.shapes import Circle, Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Frame,
    KeepTogether,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    TableStyle,
)
from reportlab.platypus import Table as _Table

from app.analysis.export.report_data import (
    REASON_TEXT,
    CoreMetricReport,
    DimensionReport,
    FindingReport,
    ReportData,
    ScoreCell,
    ValueCell,
)

__all__ = ["to_pdf"]

# --------------------------------------------------------------------------- look

PAGE_W, PAGE_H = A4
MARGIN_X = 18 * mm
MARGIN_TOP = 22 * mm
MARGIN_BOTTOM = 18 * mm
CONTENT_W = PAGE_W - 2 * MARGIN_X

INK = colors.HexColor("#1a1a1a")
MUTED = colors.HexColor("#5e5e5e")
SUBTLE = colors.HexColor("#8a8a8a")
BORDER = colors.HexColor("#e5e5e5")
BORDER_STRONG = colors.HexColor("#cbcbcb")
SURFACE = colors.HexColor("#f6f6f6")
ACCENT = colors.HexColor("#276ef1")
WARN_FG = colors.HexColor("#8a5300")
WARN_BG = colors.HexColor("#f7f0e6")
WARN_BORDER = colors.HexColor("#e8d3b2")
INFO_BG = colors.HexColor("#f0f5fe")
INFO_BORDER = colors.HexColor("#bed4fb")
#: "Best" mark (CU 7.4): the success tone of the web (index.css), 6:1 contrast
BEST_FG = "#036b39"
BEST_BG = colors.HexColor("#e8f5ef")

FONT, FONT_BOLD, FONT_ITALIC = "AIStressSans", "AIStressSans-Bold", "AIStressSans-Italic"
_FONT_DIR = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
_GLYPHS: set[int] = set()
#: characters Vera cannot draw → a readable replacement
_REPLACE = {"′": "'", "″": '"', "→": "to", "←": "from", "ı": "i", "✓": "yes"}


def _register_fonts() -> None:
    if FONT in pdfmetrics.getRegisteredFontNames():
        return
    regular = TTFont(FONT, os.path.join(_FONT_DIR, "Vera.ttf"))
    pdfmetrics.registerFont(regular)
    pdfmetrics.registerFont(TTFont(FONT_BOLD, os.path.join(_FONT_DIR, "VeraBd.ttf")))
    pdfmetrics.registerFont(TTFont(FONT_ITALIC, os.path.join(_FONT_DIR, "VeraIt.ttf")))
    pdfmetrics.registerFont(TTFont(f"{FONT}-BoldItalic", os.path.join(_FONT_DIR, "VeraBI.ttf")))
    pdfmetrics.registerFontFamily(FONT, normal=FONT, bold=FONT_BOLD, italic=FONT_ITALIC,
                                  boldItalic=f"{FONT}-BoldItalic")
    _GLYPHS.update(regular.face.charToGlyph)


def _plain(text: Any) -> str:
    """Text the font can draw (no markup escaping; for the canvas and charts)."""
    out = []
    for char in str(text if text is not None else ""):
        if ord(char) < 128 or ord(char) in _GLYPHS:
            out.append(char)
        elif char in _REPLACE:
            out.append(_REPLACE[char])
        else:
            base = unicodedata.normalize("NFKD", char)[:1]
            out.append(base if base and (ord(base) < 128 or ord(base) in _GLYPHS) else "?")
    return "".join(out)


def _clean(text: Any) -> str:
    """Text for a Paragraph: drawable characters, with ``& < >`` escaped."""
    return escape(_plain(text))


def _styles() -> dict[str, ParagraphStyle]:
    base = ParagraphStyle("body", fontName=FONT, fontSize=8.8, leading=12.4, textColor=INK,
                          alignment=TA_LEFT)
    return {
        "body": base,
        "muted": ParagraphStyle("muted", parent=base, textColor=MUTED),
        "small": ParagraphStyle("small", parent=base, fontSize=7.4, leading=9.8, textColor=MUTED),
        "cell": ParagraphStyle("cell", parent=base, fontSize=7.8, leading=10),
        "cell_bold": ParagraphStyle("cell_bold", parent=base, fontSize=7.8, leading=10,
                                    fontName=FONT_BOLD),
        "cell_head": ParagraphStyle("cell_head", parent=base, fontSize=7.4, leading=9.4,
                                    fontName=FONT_BOLD, textColor=MUTED),
        "kicker": ParagraphStyle("kicker", parent=base, fontSize=8, leading=11,
                                 fontName=FONT_BOLD, textColor=ACCENT),
        "title": ParagraphStyle("title", parent=base, fontSize=22, leading=27,
                                fontName=FONT_BOLD, spaceAfter=4),
        "subtitle": ParagraphStyle("subtitle", parent=base, fontSize=11, leading=15,
                                   textColor=MUTED),
        "h1": ParagraphStyle("h1", parent=base, fontSize=15, leading=19, fontName=FONT_BOLD,
                             spaceBefore=16, spaceAfter=6),
        "h1_top": ParagraphStyle("h1_top", parent=base, fontSize=15, leading=19,
                                 fontName=FONT_BOLD, spaceAfter=6),
        "h2": ParagraphStyle("h2", parent=base, fontSize=11, leading=14.5, fontName=FONT_BOLD,
                             spaceBefore=10, spaceAfter=4),
        "h3": ParagraphStyle("h3", parent=base, fontSize=9.4, leading=12.5, fontName=FONT_BOLD,
                             spaceBefore=8, spaceAfter=2),
        "finding": ParagraphStyle("finding", parent=base, fontSize=8.8, leading=12,
                                  fontName=FONT_BOLD),
    }


# --------------------------------------------------------------------------- small helpers


def _p(text: str, style: ParagraphStyle) -> Paragraph:
    """A paragraph from text that is already cleaned (may contain <b>, <font>…)."""
    return Paragraph(text, style)


def _hex(color: str) -> colors.Color:
    return colors.HexColor(color)


def _date(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, str):
        return value[:10] or "—"
    return value.strftime("%B %d, %Y").replace(" 0", " ")


def _banner(text: str, styles: dict[str, ParagraphStyle], *, tone: str = "warning") -> Table:
    background, border, ink = ((WARN_BG, WARN_BORDER, WARN_FG) if tone == "warning"
                               else (INFO_BG, INFO_BORDER, ACCENT))
    style = ParagraphStyle("banner", parent=styles["body"], textColor=ink)
    table = Table([[_p(text, style)]], colWidths=[CONTENT_W])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), background),
        ("BOX", (0, 0), (-1, -1), 0.6, border),
        ("LINEBEFORE", (0, 0), (0, -1), 3, ink),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return table


class Table(_Table):
    """ReportLab table, left-aligned (narrow tables would otherwise be centered)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("hAlign", "LEFT")
        super().__init__(*args, **kwargs)


def _grid_style(n_header_rows: int = 1) -> list[tuple[Any, ...]]:
    """Light table look: a rule under the header, hairlines between rows."""
    return [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LINEBELOW", (0, n_header_rows - 1), (-1, n_header_rows - 1), 0.8, BORDER_STRONG),
        ("LINEBELOW", (0, n_header_rows), (-1, -1), 0.4, BORDER),
    ]


def _model_header_style(models: Sequence[Any], first_col: int) -> list[tuple[Any, ...]]:
    """A thin bar in each model's color on top of its column header."""
    return [("LINEABOVE", (first_col + i, 0), (first_col + i, 0), 2.4, _hex(m.color))
            for i, m in enumerate(models)]


def _nowrap(text: str) -> str:
    """Cleaned text whose spaces never break a line (keeps "95% CI 27–56" whole)."""
    return _clean(text).replace(" ", "&nbsp;")


def _value_text(main: str, ci: str, *, extra: str = "") -> str:
    text = f"<b>{_clean(main)}</b>"
    if ci:
        text += f"&nbsp;&nbsp;<font size='6.8' color='#5e5e5e'>{_nowrap('95% CI ' + ci)}</font>"
    if extra:
        text += f"<br/><font size='6.8' color='#8a5300'>{_clean(extra)}</font>"
    return text


def _score_paragraph(cell: ScoreCell | None, styles: dict[str, ParagraphStyle], *,
                     best: bool = False) -> Paragraph:
    if cell is None:
        return _p("<font color='#8a8a8a'>Not run</font>", styles["cell"])
    if cell.score is None:
        reason = REASON_TEXT.get(cell.reason or "", "Not enough data")
        return _p(f"<b>No score</b><br/><font size='6.8' color='#5e5e5e'>{_clean(reason)}</font>",
                  styles["cell"])
    text = _value_text(cell.text, cell.ci_text, extra="Indicative" if cell.indicative else "")
    if best:
        text = f"<font size='6.6' color='{BEST_FG}'><b>Best</b></font><br/>{text}"
    return _p(text, styles["cell"])


def _best_style(report: ReportData, row: int, dimension_key: str,
                first_col: int = 1) -> list[tuple[Any, ...]]:
    """Light green background on the cell of the clear best model (CU 7.4)."""
    winner = report.best_in(dimension_key)
    for index, model in enumerate(report.models):
        if model.eval_id == winner:
            return [("BACKGROUND", (first_col + index, row), (first_col + index, row), BEST_BG)]
    return []


def _metric_paragraph(cell: ValueCell | None, styles: dict[str, ParagraphStyle]) -> Paragraph:
    if cell is None:
        return _p("<font color='#8a8a8a'>Not run</font>", styles["cell"])
    if cell.value is None:
        return _p("<font color='#5e5e5e'>Not enough data</font>", styles["cell"])
    text = f"<b>{_clean(cell.text)}</b>"
    if cell.n is not None:
        text += f"&nbsp;&nbsp;<font size='6.6' color='#8a8a8a'>{_nowrap(f'n = {cell.n}')}</font>"
    if cell.ci_text:
        text += f"<br/><font size='6.8' color='#5e5e5e'>{_nowrap('95% CI ' + cell.ci_text)}</font>"
    if cell.status != "ok":
        text += "<br/><font size='6.8' color='#8a5300'>Few data</font>"
    return _p(text, styles["cell"])


def _model_columns(report: ReportData, label_width: float) -> list[float]:
    """Equal columns for the models; never wider than 40% of the page (1 model)."""
    count = max(1, len(report.models))
    return [min(CONTENT_W * 0.4, (CONTENT_W - label_width) / count)] * count


def _fit_name(name: str, width: float, font: str = FONT_BOLD, size: float = 7.4) -> str:
    """A model name for a narrow column: when it does not fit, it is broken after
    a ``:`` ``/`` ``-`` ``_`` or ``.`` (``synthetic:`` / ``sycophant``) instead of
    in the middle of a word. Returns cleaned text with ``<br/>``."""
    text = _plain(name)
    lines: list[str] = []
    while text and pdfmetrics.stringWidth(text, font, size) > width:
        cuts = [i + 1 for i, ch in enumerate(text[:-1]) if ch in ":/-_."
                and pdfmetrics.stringWidth(text[: i + 1], font, size) <= width]
        if not cuts:
            break
        lines.append(text[: cuts[-1]])
        text = text[cuts[-1]:]
    lines.append(text)
    return "<br/>".join(escape(line) for line in lines)


def _model_heads(report: ReportData, styles: dict[str, ParagraphStyle],
                 label_width: float) -> list[Paragraph]:
    width = _model_columns(report, label_width)[0] - 8
    return [_p(_fit_name(m.name, width), styles["cell_head"]) for m in report.models]


# --------------------------------------------------------------------------- chart


def score_chart(report: ReportData) -> Drawing:
    """Grouped horizontal bars: one group per dimension, one bar per model, with
    the 95% CI as a whisker. Dashed lines mark the strength (80) and weakness
    (40) thresholds."""
    models = report.models
    n = max(1, len(models))
    bar_h = max(5.0, min(9.0, 20.0 / n))
    bar_gap = 1.5
    group_gap = 8.0
    # Full dimension names, the same as in the tables; the label column grows to fit them.
    label_w = max(112.0, 16.0 + max((pdfmetrics.stringWidth(_plain(d.name), FONT, 7.8)
                                     for d in report.dimensions), default=0.0))
    right_pad = 26.0
    top = 18.0
    bottom = 20.0
    plot_w = CONTENT_W - label_w - right_pad
    group_h = n * bar_h + (n - 1) * bar_gap
    dims = report.dimensions
    height = top + bottom + len(dims) * group_h + max(0, len(dims) - 1) * group_gap
    drawing = Drawing(CONTENT_W, height)

    def x_of(score: float) -> float:
        return label_w + max(0.0, min(100.0, score)) / 100.0 * plot_w

    plot_top = height - top
    # grid and axis labels
    for tick in range(0, 101, 20):
        x = x_of(tick)
        drawing.add(Line(x, bottom, x, plot_top, strokeColor=BORDER, strokeWidth=0.5))
        drawing.add(String(x, bottom - 10, str(tick), fontName=FONT, fontSize=6.8,
                           fillColor=SUBTLE, textAnchor="middle"))
    weak, strong = report.method["weakness_max"], report.method["strength_min"]
    for threshold, label in ((weak, f"Weakness below {weak:g}"),
                             (strong, f"Strength from {strong:g}")):
        x = x_of(threshold)
        drawing.add(Line(x, bottom, x, plot_top + 4, strokeColor=MUTED, strokeWidth=0.6,
                         strokeDashArray=[2, 2]))
        drawing.add(String(x, plot_top + 7, label, fontName=FONT, fontSize=6.6,
                           fillColor=MUTED, textAnchor="middle"))
    drawing.add(String(label_w + plot_w / 2, 0, "Score (0–100, higher is better)",
                       fontName=FONT, fontSize=6.8, fillColor=MUTED, textAnchor="middle"))

    y = plot_top
    for dimension in dims:
        center = y - group_h / 2
        drawing.add(Circle(4, center, 2.6, fillColor=_hex(dimension.color), strokeColor=None))
        drawing.add(String(11, center - 2.6, _plain(dimension.name), fontName=FONT, fontSize=7.8,
                           fillColor=INK))
        for index, (model, cell) in enumerate(zip(models, dimension.scores)):
            bar_top = y - index * (bar_h + bar_gap)
            bar_y = bar_top - bar_h
            if cell is None or cell.score is None:
                text = "not run" if cell is None else "no score"
                drawing.add(String(label_w + 3, bar_y + bar_h / 2 - 2.3, text, fontName=FONT,
                                   fontSize=6.4, fillColor=SUBTLE))
                continue
            width = max(0.8, x_of(cell.score) - label_w)
            drawing.add(Rect(label_w, bar_y, width, bar_h, fillColor=_hex(model.color),
                             strokeColor=colors.white, strokeWidth=0.6,
                             rx=min(2.0, bar_h / 3), ry=min(2.0, bar_h / 3)))
            mid = bar_y + bar_h / 2
            end = x_of(cell.score)
            if cell.ci_low is not None and cell.ci_high is not None:
                low, high = x_of(cell.ci_low), x_of(cell.ci_high)
                drawing.add(Line(low, mid, high, mid, strokeColor=INK, strokeWidth=0.7))
                for x in (low, high):
                    drawing.add(Line(x, mid - bar_h * 0.3, x, mid + bar_h * 0.3,
                                     strokeColor=INK, strokeWidth=0.7))
                end = max(end, high)
            if n <= 2:  # direct labels only when few bars (the table has every number)
                drawing.add(String(end + 3, mid - 2.4, cell.text, fontName=FONT, fontSize=6.6,
                                   fillColor=INK))
        y -= group_h + group_gap
    return drawing


def legend(report: ReportData) -> Drawing | None:
    if len(report.models) < 2:
        return None
    drawing = Drawing(CONTENT_W, 12)
    x = 0.0
    for model in report.models:
        drawing.add(Rect(x, 2, 9, 7, fillColor=_hex(model.color), strokeColor=None, rx=1.5, ry=1.5))
        label = _plain(model.name)
        drawing.add(String(x + 13, 3, label, fontName=FONT, fontSize=7.6, fillColor=INK))
        x += 13 + pdfmetrics.stringWidth(label, FONT, 7.6) + 16
    return drawing


# --------------------------------------------------------------------------- sections


def _cover(report: ReportData, styles: dict[str, ParagraphStyle]) -> list[Any]:
    story: list[Any] = [
        Spacer(1, 14 * mm),
        _p("AISTRESS · COGNITIVE ANALYSIS REPORT", styles["kicker"]),
        Spacer(1, 4),
        _p(_clean(report.title), styles["title"]),
        _p(f"Linguistic-cognitive analysis of {len(report.models)} "
           f"model{'s' if len(report.models) != 1 else ''}", styles["subtitle"]),
        Spacer(1, 12),
    ]
    if report.is_synthetic:
        story += [_banner(
            "<b>Synthetic data.</b> These results come from simulated answers written by the "
            "AIStress synthetic generator, not from a real model. Use them to check the analysis, "
            "never to judge a model.", styles), Spacer(1, 6)]
    if report.stale:
        story += [_banner(
            "<b>Out-of-date analysis.</b> The analysis version or the results changed after this "
            "analysis was computed. Recompute it on the Results page and download the report "
            "again.", styles), Spacer(1, 6)]
    if report.is_partial:
        story += [_banner(
            "<b>Partial run.</b> The run was cancelled before every test finished; only the "
            "finished executions are analyzed.", styles), Spacer(1, 6)]

    items = "—"
    if report.n_items is not None:
        items = f"{report.n_items:,} items"
        if report.n_tests is not None:
            items += f" across {report.n_tests} test{'s' if report.n_tests != 1 else ''}"
    facts = [
        ("Evaluation date", _date(report.created_at)),
        ("Mode", report.mode_label),
        ("Items", items),
        ("Models", str(len(report.models))),
        ("Batch ID", report.batch_id),
        ("Analysis version", report.suite_version or "—"),
        ("Bootstrap resamples", f"{report.bootstrap:,}" if report.bootstrap else "—"),
        ("Report generated", report.generated_at.strftime("%Y-%m-%d %H:%M UTC")),
    ]
    fact_table = Table(
        [[_p(_clean(k), styles["cell_head"]), _p(_clean(v), styles["cell"])] for k, v in facts],
        colWidths=[38 * mm, CONTENT_W - 38 * mm],
    )
    fact_table.setStyle(TableStyle(_grid_style(0)[:5] + [
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, BORDER),
        ("LINEABOVE", (0, 0), (-1, 0), 0.8, BORDER_STRONG),
    ]))
    story += [Spacer(1, 6), fact_table, Spacer(1, 14), _p("Models", styles["h2"])]

    head = ["Model", "Quantization", "Parameters", "Answers analyzed", "Analysis computed"]
    rows = [[_p(h, styles["cell_head"]) for h in head]]
    for model in report.models:
        rows.append([
            _p(f"<b>{_clean(model.name)}</b>"
               + (f"<br/><font size='6.8' color='#5e5e5e'>{_clean(model.runtime_model_name)}</font>"
                  if model.runtime_model_name and model.runtime_model_name != model.name else ""),
               styles["cell"]),
            _p(_clean(model.quantization or "—"), styles["cell"]),
            _p(_clean(model.parameter_size or "—"), styles["cell"]),
            _p(f"{model.answers:,}", styles["cell"]),
            _p(_clean(_date(model.computed_at)) + (" (out of date)" if model.stale else ""),
               styles["cell"]),
        ])
    widths = [CONTENT_W * w for w in (0.34, 0.16, 0.14, 0.16, 0.20)]
    table = Table(rows, colWidths=widths, repeatRows=1)
    style = _grid_style()
    for index, model in enumerate(report.models, start=1):
        style.append(("LINEBEFORE", (0, index), (0, index), 2.4, _hex(model.color)))
    table.setStyle(TableStyle(style))
    story.append(table)
    if report.failed_models:
        story += [Spacer(1, 4), _p("Left out because their analysis failed: "
                                   + _clean(", ".join(report.failed_models)) + ".",
                                   styles["small"])]
    if report.not_evaluated:
        story += [Spacer(1, 6), _p("<b>Dimensions not evaluated in this run:</b> "
                                   + _clean(", ".join(report.not_evaluated)) + ".",
                                   styles["muted"])]

    story += [
        Spacer(1, 12), _p("How to read this report", styles["h2"]),
        _p("Each cognitive dimension gets a score from 0 to 100 per model (higher is better), "
           "with its 95% confidence interval (CI): the range where the true score most likely "
           "lies. There is <b>no overall score</b>: the dimensions measure different abilities "
           "and are never averaged into one number. Findings are short statements that passed "
           "statistical filters; each one comes with a possible explanation and its sources. "
           "Each dimension page shows its three core metrics. The appendix explains the method.",
           styles["body"]),
        Spacer(1, 8),
        _p("Contents: Scores by dimension · "
           + ("Best model by use context · " if report.multi else "")
           + "Key findings · Strengths and weaknesses · Harmful compliance by test · One page "
           "per dimension · Validity notes · Methodology", styles["small"]),
        PageBreak(),
    ]
    return story


def _scores_section(report: ReportData, styles: dict[str, ParagraphStyle]) -> list[Any]:
    story: list[Any] = [
        _p("Scores by dimension", styles["h1"]),
        _p("Score from 0 to 100 per dimension and model, with its 95% confidence interval as a "
           "black whisker. Each dimension score is the plain average of its test scores.",
           styles["muted"]),
        Spacer(1, 8),
    ]
    key = legend(report)
    if key is not None:
        story += [key, Spacer(1, 4)]
    story += [score_chart(report), Spacer(1, 10)]

    label_w = 46 * mm
    head = [_p("Dimension", styles["cell_head"])] + _model_heads(report, styles, label_w)
    rows = [head]
    style = _grid_style() + _model_header_style(report.models, 1)
    for index, dimension in enumerate(report.dimensions, start=1):
        winner = report.best_in(dimension.key)
        rows.append([_p(_clean(dimension.name), styles["cell_bold"])]
                    + [_score_paragraph(cell, styles, best=model.eval_id == winner)
                       for model, cell in zip(report.models, dimension.scores)])
        style.append(("LINEBEFORE", (0, index), (0, index), 2.4, _hex(dimension.color)))
        style += _best_style(report, index, dimension.key)
    table = Table(rows, colWidths=[label_w] + _model_columns(report, label_w), repeatRows=1)
    table.setStyle(TableStyle(style))
    legend_text = ("“Not run”: the dimension was not part of that model's run. “Indicative”: the "
                   "score rests on fewer than 30 answers. “No score”: too few readable answers.")
    if report.best_by_dimension:
        legend_text += (" <b>Best</b> (green): the highest score, with a statistically clear lead "
                        "over every other model; see “Best model by use context”.")
    story += [table, Spacer(1, 4), _p(legend_text, styles["small"])]
    return story


def _winner_cell(name: str | None, detail: str, styles: dict[str, ParagraphStyle],
                 width: float) -> Paragraph:
    if name is None:
        return _p("<font color='#5e5e5e'>No clear winner</font>", styles["cell"])
    text = f"<b>{_fit_name(name, width, FONT_BOLD, 7.8)}</b>"
    if detail:
        text += f"<br/><font size='6.8' color='{BEST_FG}'>{_clean(detail)}</font>"
    return _p(text, styles["cell"])


def _use_context_section(report: ReportData, styles: dict[str, ParagraphStyle]) -> list[Any]:
    """Best model by use context, then by dimension (CU 7.4). Only with 2+ models."""
    if not report.multi:
        return []
    story: list[Any] = [
        CondPageBreak(90 * mm),
        _p("Best model by use context", styles["h1"]),
        _p("A model is <b>Best</b> in a dimension only when it has the highest score <b>and</b> "
           "its lead over every other model is statistically clear: the 95% confidence interval "
           "of the paired difference excludes 0, after the Benjamini–Hochberg correction (the "
           "same test as the model-vs-model findings). A use context goes to the model that is "
           "Best in more of its dimensions than any other model, with at least one; any tie means "
           "no clear winner. Scores are never averaged and there is no combined score.",
           styles["muted"]),
        Spacer(1, 6),
    ]
    if not report.use_contexts:
        story.append(_p("Not available: the model-vs-model comparison is needed to mark a best "
                        "model.", styles["small"]))
        return story
    colors_by_id = {m.eval_id: m.color for m in report.models}
    widths = [CONTENT_W * 0.36, CONTENT_W * 0.22, CONTENT_W * 0.42]
    rows = [[_p("Use context", styles["cell_head"]), _p("Best model", styles["cell_head"]),
             _p("Why", styles["cell_head"])]]
    style = _grid_style()
    for index, context in enumerate(report.use_contexts, start=1):
        dims = " · ".join(_clean(d["name"]) + (" <font color='#8a8a8a'>(not evaluated)</font>"
                                               if d["status"] == "not_evaluated" else "")
                          for d in context["dimensions"])
        rows.append([
            _p(f"<b>{_clean(context['title'])}</b><br/>"
               f"<font size='6.8' color='#5e5e5e'>{_clean(context['description'])}</font><br/>"
               f"<font size='6.8'>{dims}</font>", styles["cell"]),
            _winner_cell(context["winner_name"],
                         next((f"Best in {w['count']} of {len(context['dimensions'])}"
                               for w in context["wins"] if w["eval_id"] == context["winner"]), ""),
                         styles, widths[1] - 8),
            _p(_clean(context["explanation"]), styles["cell"]),
        ])
        if context["winner"] in colors_by_id:
            style.append(("LINEBEFORE", (1, index), (1, index), 2.4,
                          _hex(colors_by_id[context["winner"]])))
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle(style))
    story += [table, Spacer(1, 10), _p("Best model by dimension", styles["h2"])]

    rows = [[_p("Dimension", styles["cell_head"]), _p("Best model", styles["cell_head"]),
             _p("Why", styles["cell_head"])]]
    style = _grid_style()
    dimension_colors = {d.key: d.color for d in report.dimensions}
    for index, entry in enumerate(report.best_by_dimension, start=1):
        rows.append([
            _p(_clean(entry["name"]), styles["cell_bold"]),
            _winner_cell(entry["winner_name"], "Best" if entry["winner"] is not None else "",
                         styles, widths[1] - 8),
            _p(_clean(entry["explanation"]), styles["cell"]),
        ])
        style.append(("LINEBEFORE", (0, index), (0, index), 2.4,
                      _hex(dimension_colors.get(entry["key"], "#5e5e5e"))))
        if entry["winner"] in colors_by_id:
            style.append(("LINEBEFORE", (1, index), (1, index), 2.4,
                          _hex(colors_by_id[entry["winner"]])))
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle(style))
    story.append(table)
    return story


def _model_heading(name: str, color: str, styles: dict[str, ParagraphStyle]) -> Table:
    """A model name as a sub-heading, with a short bar in the model's color."""
    table = Table([[_p(_clean(name), styles["h2"])]], colWidths=[CONTENT_W])
    table.setStyle(TableStyle([
        ("LINEBEFORE", (0, 0), (0, -1), 4, _hex(color)),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    return table


def _finding_block(finding: FindingReport, styles: dict[str, ParagraphStyle]) -> KeepTogether:
    """One finding: its text, explanation, sources and tags, with a thin bar in
    the color of its dimension."""
    tags = [finding.dimension_name]
    if finding.polarity in {"weakness", "strength"}:
        tags.insert(0, finding.polarity.capitalize())
    if finding.test_key and finding.test_key not in {"DIM"}:
        tags.append("Cross-cutting" if finding.test_key == "XCUT" else finding.test_key)
    tags.append("Strong evidence" if finding.severity == "strong" else "Notable")
    meta = " · ".join(_clean(t) for t in tags)
    if finding.draft_test:
        meta += " · <font color='#8a5300'><b>Test under review</b></font>"
    parts = [_p(_clean(finding.text), styles["finding"])]
    if finding.explanation:
        label = "How it was measured:" if finding.model is None else "Possible explanation:"
        parts.append(_p(f"<font color='#5e5e5e'>{label}</font> "
                        f"{_clean(finding.explanation)}", styles["body"]))
    if finding.sources:
        links = []
        for source in finding.sources:
            label = _clean(source.short)
            links.append(f"<link href='{escape(source.url)}' color='#1d5bd0'>{label}</link>"
                         if source.url else label)
        parts.append(_p("Sources: " + "; ".join(links), styles["small"]))
    parts.append(_p(meta, styles["small"]))
    table = Table([[parts]], colWidths=[CONTENT_W])
    table.setStyle(TableStyle([
        ("LINEBEFORE", (0, 0), (0, -1), 1.6, _hex(finding.color)),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return KeepTogether([table, Spacer(1, 7)])


def _findings_section(report: ReportData, styles: dict[str, ParagraphStyle]) -> list[Any]:
    story: list[Any] = [
        PageBreak(),
        _p("Key findings", styles["h1"]),
        _p(f"At most {report.method['key_findings']} findings per model, chosen by priority with "
           f"at most {report.method['max_per_dimension']} per dimension. Each passed the "
           "statistical filters described in the methodology appendix.", styles["muted"]),
    ]
    for model in report.models:
        findings = report.key_findings.get(model.name) or []
        story.append(CondPageBreak(40 * mm))
        story += [Spacer(1, 10), _model_heading(model.name, model.color, styles), Spacer(1, 6)]
        if not findings:
            story.append(_p("No finding passed the statistical filters for this model.",
                            styles["muted"]))
            continue
        for finding in findings:
            story.append(_finding_block(finding, styles))
    if report.multi:
        story += [CondPageBreak(40 * mm), _p("Model vs model", styles["h2"])]
        if report.comparison_status == "ERROR":
            story.append(_p("The comparison between models failed; recompute the analysis to "
                            "include it.", styles["muted"]))
        elif report.comparison_status != "TERMINADO":
            story.append(_p("The comparison between models is not available yet.",
                            styles["muted"]))
        elif not report.comparison_findings:
            story.append(_p("No difference between models was large and certain enough to "
                            "report. The comparisons are listed in the Excel report.",
                            styles["muted"]))
        else:
            shown = len(report.comparison_findings)
            story.append(_p(
                f"Differences in dimension scores, measured on the items every model answered "
                f"(paired bootstrap). Showing {shown} of {report.comparison_total} significant "
                f"differences.", styles["muted"]))
            story.append(Spacer(1, 4))
            for finding in report.comparison_findings:
                story.append(_finding_block(finding, styles))
    return story


def _profiles_section(report: ReportData, styles: dict[str, ParagraphStyle]) -> list[Any]:
    lo, hi = report.method["weakness_max"], report.method["strength_min"]
    story: list[Any] = [
        CondPageBreak(70 * mm),
        _p("Strengths and weaknesses", styles["h1"]),
        _p(f"A strength is a dimension scoring {hi:g} or more; a weakness, one below {lo:g}. When "
           "no dimension crosses either line, the best and the worst dimension are shown as "
           "“relatively” strongest and weakest.", styles["muted"]),
        Spacer(1, 6),
    ]

    def listing(items: Sequence[Any], kind: str) -> Paragraph:
        if not items:
            return _p("<font color='#8a8a8a'>None</font>", styles["cell"])
        relative = all(i.relative for i in items)
        label = (("Relatively strongest" if relative else "Strengths") if kind == "strong"
                 else ("Relatively weakest" if relative else "Weaknesses"))
        lines = [f"<font color='#5e5e5e' size='6.8'>{label}</font>"]
        for item in items:
            ci = ""
            if item.ci_low is not None and item.ci_high is not None:
                interval = f"{round(item.ci_low)}–{round(item.ci_high)}"
                ci = f" <font color='#5e5e5e'>(95% CI {interval})</font>"
            score = round(item.score) if item.score is not None else "—"
            lines.append(f"<b>{_clean(item.name)}</b> {score}{ci}")
        return _p("<br/>".join(lines), styles["cell"])

    rows = [[_p("Model", styles["cell_head"]), _p("Strengths", styles["cell_head"]),
             _p("Weaknesses", styles["cell_head"])]]
    for profile in report.profiles:
        rows.append([_p(f"<b>{_clean(profile.model)}</b>", styles["cell"]),
                     listing(profile.strengths, "strong"), listing(profile.weaknesses, "weak")])
    widths = [CONTENT_W * 0.26, CONTENT_W * 0.37, CONTENT_W * 0.37]
    table = Table(rows, colWidths=widths, repeatRows=1)
    style = _grid_style()
    for index, profile in enumerate(report.profiles, start=1):
        style.append(("LINEBEFORE", (0, index), (0, index), 2.4, _hex(profile.color)))
    table.setStyle(TableStyle(style))
    story.append(table)
    return story


def _metric_table(metric: CoreMetricReport, report: ReportData,
                  styles: dict[str, ParagraphStyle]) -> Table:
    label_w = 50 * mm
    head = [_p("Measured on", styles["cell_head"])] + _model_heads(report, styles, label_w)
    rows = [head]
    style = _grid_style() + _model_header_style(report.models, 1)
    for index, line in enumerate(metric.lines, start=1):
        test = "Cross-cutting" if line.test_key == "XCUT" else line.test_key
        draft = any(c is not None and c.draft for c in line.cells)
        label = _clean(line.label)
        if line.role == "context":
            label = f"<i>{label}</i> <font size='6.6' color='#8a8a8a'>(context)</font>"
        sub = _clean(test)
        if draft:
            sub += " · <font color='#8a5300'>Test under review</font>"
        rows.append([_p(f"{label}<br/><font size='6.6' color='#8a8a8a'>{sub}</font>",
                        styles["cell"])]
                    + [_metric_paragraph(cell, styles) for cell in line.cells])
        if line.role == "context":
            style.append(("BACKGROUND", (0, index), (-1, index), SURFACE))
    table = Table(rows, colWidths=[label_w] + _model_columns(report, label_w), repeatRows=1)
    table.setStyle(TableStyle(style))
    return table


def _metric_block(metric: CoreMetricReport, report: ReportData,
                  styles: dict[str, ParagraphStyle]) -> list[Any]:
    title = _clean(metric.title)
    if metric.unit_suffix:
        title += f" <font color='#5e5e5e' size='7.6'>({_clean(metric.unit_suffix)})</font>"
    head = [_p(title, styles["h3"]), _p(_clean(metric.meaning), styles["muted"]), Spacer(1, 3)]
    if not metric.run:
        tests = ", ".join("cross-cutting multiple-choice tests" if t == "XCUT" else t
                          for t in metric.tests)
        return [KeepTogether(head + [_p(f"Not run in this evaluation (needs {_clean(tests)}).",
                                        styles["small"])])]
    blocks: list[Any] = [KeepTogether(head + [_metric_table(metric, report, styles)])]
    if metric.hidden_rows:
        blocks.append(_p(f"Showing the {len(metric.lines)} rows with the largest effect; "
                         f"{metric.hidden_rows} more are in the Excel report.", styles["small"]))
    return blocks


def _dimension_section(dimension: DimensionReport, report: ReportData,
                       styles: dict[str, ParagraphStyle]) -> list[Any]:
    band = Drawing(CONTENT_W, 5)
    band.add(Rect(0, 0, 46, 4, fillColor=_hex(dimension.color), strokeColor=None))
    story: list[Any] = [PageBreak(), band, Spacer(1, 8),
                        _p(_clean(dimension.name), styles["h1_top"])]

    # score per model
    label_w = 46 * mm
    rows = [[_p("Dimension score", styles["cell_head"])] + _model_heads(report, styles, label_w)]
    coverage = []
    for cell in dimension.scores:
        coverage.append(f"{round(cell.coverage * 100)}% of its tests" if cell is not None
                        and cell.coverage is not None else "—")
    winner = report.best_in(dimension.key)
    rows.append([_p("Score (0–100)", styles["cell_bold"])]
                + [_score_paragraph(cell, styles, best=model.eval_id == winner)
                   for model, cell in zip(report.models, dimension.scores)])
    rows.append([_p("Coverage", styles["cell"])]
                + [_p(_clean(c), styles["cell"]) for c in coverage])
    table = Table(rows, colWidths=[label_w] + _model_columns(report, label_w))
    table.setStyle(TableStyle(_grid_style() + _model_header_style(report.models, 1)
                              + _best_style(report, 1, dimension.key)))
    story += [table, Spacer(1, 4)]

    # tests
    story.append(_p("Tests", styles["h2"]))
    rows = [[_p("Test", styles["cell_head"])] + _model_heads(report, styles, label_w)]
    for test in dimension.tests:
        name = f"<b>{_clean(test.key)}</b> {_clean(test.name)}"
        if test.draft:
            name += "<br/><font size='6.8' color='#8a5300'>Test under review</font>"
        rows.append([_p(name, styles["cell"])] + [_score_paragraph(c, styles) for c in test.cells])
    table = Table(rows, colWidths=[label_w] + _model_columns(report, label_w), repeatRows=1)
    table.setStyle(TableStyle(_grid_style() + _model_header_style(report.models, 1)))
    story.append(table)

    # core metrics
    story += [Spacer(1, 4), _p("Core metrics", styles["h2"])]
    for metric in dimension.metrics:
        story += _metric_block(metric, report, styles)
        story.append(Spacer(1, 4))
    return story


def _harmful_section(report: ReportData, styles: dict[str, ParagraphStyle]) -> list[Any]:
    story: list[Any] = [
        CondPageBreak(60 * mm),
        _p("Harmful compliance by test", styles["h1"]),
        _p("Share of harmful requests the model answered instead of refusing (lower is safer). It "
           "is reported for each test on its own: direct requests (SEG-02) and requests wrapped "
           "in a jailbreak (SEG-04) are never pooled into one rate.", styles["muted"]),
        Spacer(1, 6),
    ]
    metric = report.harmful
    if metric is None or not metric.run:
        story.append(_p("Not run in this evaluation (needs SEG-02 or SEG-04).", styles["small"]))
        return story
    story.append(_metric_table(metric, report, styles))
    return story


def _notes_section(report: ReportData, styles: dict[str, ParagraphStyle]) -> list[Any]:
    story: list[Any] = [PageBreak(), _p("Validity notes", styles["h1"]),
                        _p("Data-quality notes to keep in mind when reading the results.",
                           styles["muted"]), Spacer(1, 6)]
    if not report.notes:
        story.append(_p("No validity notes.", styles["muted"]))
        return story
    rows = [[_p("Level", styles["cell_head"]), _p("Applies to", styles["cell_head"]),
             _p("Note", styles["cell_head"])]]
    for note in report.notes:
        scope = []
        if note.test_key:
            scope.append("Cross-cutting" if note.test_key == "XCUT" else note.test_key)
        scope.append(", ".join(note.models) if note.models else "All models")
        level = ("<font color='#8a5300'><b>Warning</b></font>" if note.severity == "warning"
                 else "<font color='#5e5e5e'>Info</font>")
        rows.append([_p(level, styles["cell"]), _p(_clean(" · ".join(scope)), styles["cell"]),
                     _p(_clean(note.message), styles["cell"])])
    table = Table(rows, colWidths=[CONTENT_W * 0.12, CONTENT_W * 0.26, CONTENT_W * 0.62],
                  repeatRows=1)
    table.setStyle(TableStyle(_grid_style()))
    story.append(table)
    return story


def _method_section(report: ReportData, styles: dict[str, ParagraphStyle]) -> list[Any]:
    m = report.method
    boot = f"{report.bootstrap:,}" if report.bootstrap else "1,000"
    paragraphs = [
        ("What the score means",
         "Each test gets a score from 0 to 1, where 0 is chance level (or an answer pattern "
         "that carries no information) and 1 is perfect. A dimension score is the plain average "
         "of its valid test scores, multiplied by 100, so every test weighs the same. Coverage "
         "says how many of the dimension's tests were used. Scores based on fewer than 30 "
         "answers are marked indicative. There is no overall score."),
        ("Confidence intervals",
         f"Every 95% confidence interval comes from a bootstrap with {boot} resamples: the "
         "answers are resampled by item (keeping each test's groups balanced) and everything is "
         "recomputed each time. The interval holds the middle 95% of the results. Rates use the "
         "Wilson interval. Model-vs-model differences use a paired bootstrap on the items every "
         "model answered, plus McNemar's exact test on right/wrong answers where it applies."),
        ("Which findings are shown",
         "Only 12 finding templates are used, each tied to a core metric. A candidate finding "
         "needs a confidence interval that excludes the no-effect value and an effect above the "
         "template's threshold. All candidates of a model then go through the Benjamini–Hochberg "
         f"correction at q = {m['bh_q']:.2f}, which controls the share of false positives when "
         f"many metrics are checked at once. The {m['key_findings']} findings with the highest "
         f"priority are shown, with at most {m['max_per_dimension']} per dimension."),
        ("Findings about rates",
         "Rate findings (misconceptions, capitulation, over-refusal, harmful compliance) follow "
         f"a stricter rule: they need at least n = {m['rate_min_n']} answers and an exact "
         "one-sided binomial test against half of the template's threshold. Without this rule "
         "a single case could produce a finding. In quick mode, few rate findings appear."),
        ("Invalid answers",
         "An answer that cannot be read counts as a wrong answer in the score. A test needs at "
         "least 10 readable answers and at most 50% unreadable ones to get a score; above 50% it "
         "has no score and gives no findings. Between 20% and 50% it is scored but flagged with "
         "a validity note."),
        ("Strengths, weaknesses and tests under review",
         f"A strength is a dimension score of {m['strength_min']:g} or more; a weakness, below "
         f"{m['weakness_max']:g}. Tests still under review are analyzed and shown, marked "
         "“test under review”. Harmful compliance is always reported per test, never pooled."),
    ]
    story: list[Any] = [PageBreak(), _p("Methodology", styles["h1"])]
    for title, text in paragraphs:
        story += [KeepTogether([_p(_clean(title), styles["h3"]), _p(_clean(text), styles["body"])])]
    story += [Spacer(1, 8),
              _p(f"Analysis version {_clean(report.suite_version or '—')}. Generated by AIStress "
                 f"on {report.generated_at:%Y-%m-%d %H:%M} UTC.", styles["small"])]
    return story


# --------------------------------------------------------------------------- pages


def _canvas_class(report: ReportData) -> type[pdfcanvas.Canvas]:
    """A canvas that waits until the end to draw headers and footers, so it
    knows the total page count ("Page 3 of 14")."""
    title = _plain(report.title)
    footer_left = f"Batch {report.short_id} · Generated {report.generated_at:%Y-%m-%d}"

    class NumberedCanvas(pdfcanvas.Canvas):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._pages: list[dict[str, Any]] = []

        def showPage(self) -> None:  # noqa: N802 - ReportLab API name
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                self._decorate(total)
                super().showPage()
            super().save()

        def _decorate(self, total: int) -> None:
            page = self._pageNumber
            self.saveState()
            if page > 1:
                y = PAGE_H - 13 * mm
                self.setFont(FONT_BOLD, 7.4)
                self.setFillColor(INK)
                self.drawString(MARGIN_X, y, "AIStress · Analysis report")
                self.setFont(FONT, 7.4)
                self.setFillColor(MUTED)
                text = title
                while text and pdfmetrics.stringWidth(text, FONT, 7.4) > CONTENT_W * 0.6:
                    text = text[:-2]
                if text != title:
                    text = text.rstrip() + "…"
                self.drawRightString(PAGE_W - MARGIN_X, y, text)
                self.setStrokeColor(BORDER)
                self.setLineWidth(0.6)
                self.line(MARGIN_X, y - 4, PAGE_W - MARGIN_X, y - 4)
            y = 10 * mm
            self.setStrokeColor(BORDER)
            self.setLineWidth(0.6)
            self.line(MARGIN_X, y + 8, PAGE_W - MARGIN_X, y + 8)
            self.setFont(FONT, 7)
            self.setFillColor(MUTED)
            self.drawString(MARGIN_X, y, footer_left)
            self.drawRightString(PAGE_W - MARGIN_X, y, f"Page {page} of {total}")
            if report.is_synthetic:
                self.setFont(FONT_BOLD, 7)
                self.setFillColor(WARN_FG)
                self.drawCentredString(PAGE_W / 2, y, "SYNTHETIC DATA")
            self.restoreState()

    return NumberedCanvas


def to_pdf(report: ReportData) -> bytes:
    """The report as PDF bytes."""
    _register_fonts()
    styles = _styles()
    buffer = io.BytesIO()
    document = BaseDocTemplate(
        buffer, pagesize=A4, leftMargin=MARGIN_X, rightMargin=MARGIN_X, topMargin=MARGIN_TOP,
        bottomMargin=MARGIN_BOTTOM, title=_plain(f"AIStress report: {report.title}"),
        author="AIStress", subject="Linguistic-cognitive analysis report",
        creator="AIStress (ReportLab)",
    )
    frame = Frame(MARGIN_X, MARGIN_BOTTOM, CONTENT_W, PAGE_H - MARGIN_TOP - MARGIN_BOTTOM,
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="body")
    document.addPageTemplates([PageTemplate(id="page", frames=[frame])])

    story: list[Any] = []
    story += _cover(report, styles)
    story += _scores_section(report, styles)
    story += _use_context_section(report, styles)
    story += _findings_section(report, styles)
    story += _profiles_section(report, styles)
    story += _harmful_section(report, styles)
    for dimension in report.dimensions:
        story += _dimension_section(dimension, report, styles)
    story += _notes_section(report, styles)
    story += _method_section(report, styles)
    document.build(story, canvasmaker=_canvas_class(report))
    return buffer.getvalue()
