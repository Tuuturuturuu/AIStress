"""Excel analysis report (CU 6.3), written with openpyxl.

``to_xlsx(report)`` turns a ``ReportData`` (``report_data.py``) into the bytes
of a workbook with seven sheets:

* **Summary** – the evaluation (name, batch, mode, date, items, the
  "Synthetic data" flag…) and one row per model;
* **Scores** – one row per model × dimension and model × test, 0–100 with CIs;
* **Core metrics** – one row per model × core metric × row (test, n level,
  wrapper…), in the metric's own unit (proportions as 0–1 with a % format);
* **Findings** – every finding of every model (``Key finding`` = shown in the
  PDF) and the model-vs-model findings;
* **Model comparison** – the paired differences between models (dimension,
  test and core-metric scope);
* **Best model** – the clear best model per dimension and per use context
  (CU 7.4, ``best_model.py``; only with 2 or more models);
* **Validity notes** – data-quality notes, stale analysis, tests under review.

Every sheet has a bold header row frozen at the top, fixed column widths and
numbers stored as numbers (never as text), so they can be sorted and charted.
Empty cells mean "no value". There is no overall score (contract §20).
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.analysis.export.report_data import REASON_TEXT, ReportData

__all__ = ["SHEETS", "to_xlsx"]

SHEETS = ("Summary", "Scores", "Core metrics", "Findings", "Model comparison", "Best model",
          "Validity notes")

HEADER_FONT = Font(bold=True)
HEADER_FILL = PatternFill("solid", fgColor="F6F6F6")
WARNING_FONT = Font(bold=True, color="8A5300")
WRAP = Alignment(wrap_text=True, vertical="top")
# Characters that XML 1.0 (and so XLSX) cannot store; same set as routers/exports.py.
ILLEGAL_XLSX_CHARS = re.compile(r"[\000-\010]|[\013-\014]|[\016-\037]")
PERCENT = "0.0%"
DECIMAL = "0.000"
SCORE = "0.0"


def _value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)  # Excel has no time zones (UTC wall time)
    if isinstance(value, str):
        return ILLEGAL_XLSX_CHARS.sub("", value)
    return value


def _sheet(workbook: Workbook, title: str, columns: Sequence[tuple[str, float]]) -> Worksheet:
    """A sheet with a bold, frozen header row and the given column widths."""
    sheet = workbook.create_sheet(title)
    sheet.append([name for name, _ in columns])
    for index, (_, width) in enumerate(columns, start=1):
        cell = sheet.cell(row=1, column=index)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    return sheet


def _append(sheet: Worksheet, values: Iterable[Any], formats: dict[int, str] | None = None,
            wrap: Iterable[int] = ()) -> None:
    """Append a row; ``formats`` maps 1-based columns to number formats."""
    row = [_value(v) for v in values]
    sheet.append(row)
    line = sheet.max_row
    for column, number_format in (formats or {}).items():
        sheet.cell(row=line, column=column).number_format = number_format
    for column in wrap:
        sheet.cell(row=line, column=column).alignment = WRAP
    for column, value in enumerate(row, start=1):
        if isinstance(value, str) and value.startswith("="):
            sheet.cell(row=line, column=column).data_type = "s"  # text, not a formula


def _parse_date(value: str | None) -> datetime | str | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return value


def _yes(value: bool) -> str:
    return "Yes" if value else "No"


# --------------------------------------------------------------------------- sheets


def _summary(workbook: Workbook, report: ReportData) -> None:
    sheet = _sheet(workbook, "Summary", [("Field", 26), ("Value", 46)])
    for letter, width in zip("CDEF", (16, 14, 18, 22)):
        sheet.column_dimensions[letter].width = width
    rows: list[tuple[str, Any]] = [
        ("Report", "AIStress linguistic-cognitive analysis report"),
        ("Evaluation", report.title),
        ("Batch ID", report.batch_id),
        ("Synthetic data", _yes(report.is_synthetic)),
        ("Partial run", _yes(report.is_partial)),
        ("Out-of-date analysis", _yes(report.stale)),
        ("Mode", report.mode_label),
        ("Evaluation date", report.created_at),
        ("Items", report.n_items),
        ("Tests", report.n_tests),
        ("Models", len(report.models)),
        ("Analysis version", report.suite_version),
        ("Bootstrap resamples", report.bootstrap),
        ("Report generated (UTC)", report.generated_at),
        ("Overall score", "None: each dimension is scored on its own (0–100)"),
    ]
    for field, value in rows:
        _append(sheet, [field, value],
                formats={2: "yyyy-mm-dd hh:mm"} if isinstance(value, datetime) else None)
        sheet.cell(row=sheet.max_row, column=1).font = HEADER_FONT
        if field == "Synthetic data" and report.is_synthetic:
            sheet.cell(row=sheet.max_row, column=2).font = WARNING_FONT
        if field == "Out-of-date analysis" and report.stale:
            sheet.cell(row=sheet.max_row, column=2).font = WARNING_FONT
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            sheet.cell(row=sheet.max_row, column=2).alignment = Alignment(horizontal="left")

    sheet.append([])
    heading = ["Model", "Eval ID", "Quantization", "Parameters", "Answers analyzed",
               "Analysis computed"]
    sheet.append(heading)
    for column in range(1, len(heading) + 1):
        sheet.cell(row=sheet.max_row, column=column).font = HEADER_FONT
        sheet.cell(row=sheet.max_row, column=column).fill = HEADER_FILL
    for model in report.models:
        _append(sheet, [model.name, model.eval_id, model.quantization, model.parameter_size,
                        model.answers, _parse_date(model.computed_at)], {6: "yyyy-mm-dd hh:mm"})


def _scores(workbook: Workbook, report: ReportData) -> None:
    sheet = _sheet(workbook, "Scores", [
        ("Model", 26), ("Eval ID", 9), ("Level", 11), ("Dimension", 30), ("Test key", 10),
        ("Test name", 40), ("Score (0–100)", 13), ("CI low", 9), ("CI high", 9),
        ("Status", 18), ("No-score reason", 40), ("Valid answers", 13), ("Coverage", 10),
        ("Indicative", 11), ("Test under review", 17),
    ])
    formats = {7: SCORE, 8: SCORE, 9: SCORE, 13: PERCENT}
    for index, model in enumerate(report.models):
        for dimension in report.dimensions:
            cell = dimension.scores[index]
            if cell is not None:
                _append(sheet, [model.name, model.eval_id, "Dimension", dimension.name, None, None,
                                cell.score, cell.ci_low, cell.ci_high, cell.status, None, None,
                                cell.coverage, _yes(cell.indicative), None], formats)
            for test in dimension.tests:
                score = test.cells[index]
                if score is None:
                    continue
                reason = REASON_TEXT.get(score.reason or "") if score.score is None else None
                _append(sheet, [model.name, model.eval_id, "Test", dimension.name, test.key,
                                test.name, score.score, score.ci_low, score.ci_high, score.status,
                                reason, score.n_valid, None, None, _yes(test.draft)], formats)


def _core(workbook: Workbook, report: ReportData) -> None:
    sheet = _sheet(workbook, "Core metrics", [
        ("Model", 26), ("Eval ID", 9), ("Dimension", 28), ("Core metric", 30),
        ("Metric ID", 30), ("Row", 30), ("Role", 9), ("Test key", 10), ("Value", 11),
        ("CI low", 11), ("CI high", 11), ("n", 8), ("Unit", 12), ("Status", 18),
        ("Effect size band", 16), ("Test under review", 17), ("What it means", 70),
    ])
    for index, model in enumerate(report.models):
        for dimension in report.dimensions:
            for metric in dimension.metrics:
                for line in metric.lines:
                    cell = line.cells[index]
                    if cell is None:
                        continue
                    number = PERCENT if cell.fmt == "percent" else DECIMAL
                    _append(sheet, [
                        model.name, model.eval_id, dimension.name, metric.title, metric.id,
                        line.label, line.role, line.test_key, cell.value, cell.ci_low,
                        cell.ci_high, cell.n, cell.unit or None, cell.status, cell.band,
                        _yes(cell.draft), metric.meaning,
                    ], {9: number, 10: number, 11: number})


def _findings(workbook: Workbook, report: ReportData) -> None:
    sheet = _sheet(workbook, "Findings", [
        ("Scope", 15), ("Model", 26), ("Key finding", 11), ("Dimension", 26), ("Test key", 10),
        ("Polarity", 10), ("Severity", 10), ("Priority", 9), ("Finding", 70),
        ("Possible explanation", 60), ("Sources", 40), ("Test under review", 17),
        ("p-value", 10), ("q-value (BH)", 12), ("Finding ID", 34),
    ])
    rows = [("Model", f) for f in report.all_findings]
    rows += [("Model vs model", f) for f in report.comparison_findings]
    for scope, finding in rows:
        _append(sheet, [
            scope, finding.model or "—", _yes(finding.is_key), finding.dimension_name,
            finding.test_key, finding.polarity, finding.severity, finding.priority, finding.text,
            finding.explanation, "; ".join(s.short for s in finding.sources),
            _yes(finding.draft_test), finding.p_value, finding.q_value, finding.id,
        ], {8: "0.00", 13: "0.0000", 14: "0.0000"}, wrap=(9, 10))


def _comparison(workbook: Workbook, report: ReportData) -> None:
    sheet = _sheet(workbook, "Model comparison", [
        ("Model A", 26), ("Model B", 26), ("Scope", 11), ("Key", 30), ("Dimension", 20),
        ("Test key", 10), ("Metric ID", 26), ("A value", 10), ("B value", 10),
        ("Difference (A − B)", 17), ("CI low", 10), ("CI high", 10), ("p (bootstrap)", 13),
        ("McNemar p", 11), ("Significant", 11),
    ])
    if not report.multi:
        _append(sheet, ["Only one model in this evaluation: there is nothing to compare."])
        return
    if not report.comparisons:
        _append(sheet, ["The model-vs-model comparison is not available."])
        return
    order = {"dimension": 0, "test": 1, "metric": 2}
    for row in sorted(report.comparisons, key=lambda r: (order.get(r.scope, 9), r.key, r.a, r.b)):
        number = SCORE if row.scope in {"dimension", "test"} else DECIMAL
        _append(sheet, [
            row.a, row.b, row.scope, row.key, row.dimension, row.test_key, row.metric_id,
            row.a_value, row.b_value, row.delta, row.ci_low, row.ci_high, row.p_boot,
            row.mcnemar_p, None if row.significant is None else _yes(row.significant),
        ], {8: number, 9: number, 10: number, 11: number, 12: number, 13: "0.0000",
            14: "0.0000"})


def _best(workbook: Workbook, report: ReportData) -> None:
    """One row per dimension, then one per use context (CU 7.4). No averages."""
    sheet = _sheet(workbook, "Best model", [
        ("Level", 12), ("Name", 32), ("Dimensions", 46), ("Result", 16), ("Best model", 26),
        ("Clear wins", 30), ("Closest model", 26), ("Lead (points)", 13), ("CI low", 9),
        ("CI high", 9), ("Explanation", 90),
    ])
    if not report.multi:
        _append(sheet, ["Only one model in this evaluation: there is no best model to mark."])
        return
    if not report.use_contexts:
        _append(sheet, ["The model-vs-model comparison is not available, so no best model can "
                        "be marked."])
        return
    result = {"best": "Best", "no_clear_winner": "No clear winner"}
    for entry in report.best_by_dimension:
        closest = entry.get("closest") or {}
        ci = closest.get("ci") or [None, None]
        _append(sheet, [
            "Dimension", entry["name"], None, result.get(entry["status"], entry["status"]),
            entry["winner_name"], None, closest.get("name"), closest.get("delta"), ci[0], ci[1],
            entry["explanation"],
        ], {8: SCORE, 9: SCORE, 10: SCORE}, wrap=(11,))
    for context in report.use_contexts:
        dimensions = "; ".join(  # "; " because some names contain "and" or commas
            d["name"] + (" (not evaluated)" if d["status"] == "not_evaluated" else "")
            for d in context["dimensions"])
        wins = "; ".join(f"{w['name']}: {w['count']}" for w in context["wins"]) or None
        _append(sheet, [
            "Use context", context["title"], dimensions,
            result.get(context["status"], context["status"]), context["winner_name"], wins,
            None, None, None, None, context["explanation"],
        ], wrap=(3, 11))


def _notes(workbook: Workbook, report: ReportData) -> None:
    sheet = _sheet(workbook, "Validity notes", [
        ("Severity", 10), ("Kind", 22), ("Test key", 10), ("Models", 34), ("Note", 100),
    ])
    for note in report.notes:
        _append(sheet, [note.severity, note.kind, note.test_key,
                        ", ".join(note.models) if note.models else "All models", note.message],
                wrap=(5,))


def to_xlsx(report: ReportData) -> bytes:
    """The report as the bytes of an .xlsx workbook."""
    workbook = Workbook()
    workbook.remove(workbook.active)
    _summary(workbook, report)
    _scores(workbook, report)
    _core(workbook, report)
    _findings(workbook, report)
    _comparison(workbook, report)
    _best(workbook, report)
    _notes(workbook, report)
    workbook.properties.title = f"AIStress report: {report.title}"
    workbook.properties.creator = "AIStress"
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
