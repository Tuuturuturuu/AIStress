"""Analysis report (CU 6.3): ``GET /api/evaluations/{batch_id}/analysis/report``
as PDF and Excel, built from synthetic batches in an in-memory SQLite database
(the same ``world`` fixture as ``test_analysis_api.py``)."""

from __future__ import annotations

import io
import re

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app import models
from app.analysis import service
from app.analysis.export.report_data import MODEL_COLORS, ReportSource, SourceModel, build_report
from app.analysis.export.report_pdf import to_pdf
from app.analysis.export.report_xlsx import SHEETS, to_xlsx
from app.analysis.synthetic.generate import generate_evaluation
from app.analysis.types import AnalysisDocument
from tests.test_analysis_api import World, world  # noqa: F401 - shared fixture

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PENDING = {"detail": "Analysis is not available yet.", "status": "PENDIENTE"}


def _path(batch_id: str, fmt: str = "pdf") -> str:
    return f"/api/evaluations/{batch_id}/analysis/report?format={fmt}"


def _pages(pdf: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page[^s]", pdf))


def _workbook(content: bytes):
    return load_workbook(io.BytesIO(content))


def _summary(workbook) -> dict[str, object]:
    sheet = workbook["Summary"]
    out = {}
    for field, value, *_ in sheet.iter_rows(min_row=2, values_only=True):
        if field is None:
            break
        out[field] = value
    return out


def _source(world: World, batch_id: str, **overrides) -> ReportSource:
    """The ReportSource of a stored batch, built by hand (unit tests of the builder)."""
    with world.factory() as session:
        evaluations = session.scalars(select(models.Evaluation).where(
            models.Evaluation.batch_id == batch_id).order_by(models.Evaluation.eval_id)).all()
        entries = []
        for evaluation in evaluations:
            row = service.current_analysis(session, evaluation.eval_id)
            entries.append(SourceModel(
                eval_id=evaluation.eval_id, name=evaluation.model.name, status="TERMINADO",
                document=AnalysisDocument.from_dict(row.document),
            ))
        batch = service.current_batch_analysis(session, batch_id)
        return ReportSource(
            batch_id=batch_id, batch_name=evaluations[0].name, mode=evaluations[0].mode,
            created_at=evaluations[0].timestamp, models=entries,
            batch_document=batch.document if batch else None,
            comparison_status="TERMINADO" if batch else None, **overrides,
        )


# --------------------------------------------------------------------------- access


def test_report_needs_the_owner_and_a_finished_analysis(world: World) -> None:
    batch_id, [eval_id] = world.batch(["ideal"], analyze=False)
    for fmt in ("pdf", "xlsx"):
        assert world.call("GET", _path(batch_id, fmt), cookie=None).status_code == 401
        other = world.call("GET", _path(batch_id, fmt), cookie="bob")
        assert other.status_code == 404
        assert other.json() == {"detail": "Evaluation was not found."}
        missing = world.call("GET", _path(batch_id, fmt))
        assert missing.status_code == 404 and missing.json() == PENDING
    assert world.call("GET", _path(batch_id, "docx")).status_code == 422
    assert world.call("GET", _path("no-such-batch")).status_code == 404

    # analysis on its way → 409
    assert service.mark_pending(world.factory, eval_id) is not None
    busy = world.call("GET", _path(batch_id))
    assert busy.status_code == 409
    assert busy.json()["detail"] == "The analysis is still being computed. Try again in a moment."


def test_report_is_409_while_an_evaluation_is_running(world: World) -> None:
    batch_id, ids = world.batch(["ideal", "random"])
    assert world.call("GET", _path(batch_id)).status_code == 200
    with world.factory() as session:
        session.get(models.Evaluation, ids[1]).status = models.EvaluationStatus.EN_EJECUCION
        session.commit()
    for fmt in ("pdf", "xlsx"):
        response = world.call("GET", _path(batch_id, fmt))
        assert response.status_code == 409
        assert response.json()["detail"] == "The evaluation is still running."


# --------------------------------------------------------------------------- PDF


def test_pdf_report_for_two_synthetic_models(world: World) -> None:
    batch_id, ids = world.batch(["biased_old", "overconfident"])
    response = world.call("GET", _path(batch_id))
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    short = batch_id.replace("-", "")[:8]
    disposition = response.headers["content-disposition"]
    pattern = rf'attachment; filename="aistress-report-{short}-\d{{4}}-\d{{2}}-\d{{2}}\.pdf"'
    assert re.fullmatch(pattern, disposition), disposition
    pdf = response.content
    assert pdf.startswith(b"%PDF")
    assert pdf.rstrip().endswith(b"%%EOF")
    # cover + scores + findings + 4 dimension pages + notes + methodology at least
    assert _pages(pdf) >= 8
    assert b"AIStress report" in pdf  # document title in the metadata


def test_report_content_in_quick_mode_with_missing_dimensions(world: World) -> None:
    batch_id, ids = world.batch(["biased_old", "overconfident"])
    report = build_report(_source(world, batch_id))
    assert report.is_synthetic and report.mode == "quick" and report.multi
    assert [m.eval_id for m in report.models] == ids
    assert [m.color for m in report.models] == list(MODEL_COLORS[:2])
    # quick run with 4 tests: 4 dimensions shown, the other 5 listed as not evaluated
    assert [d.key for d in report.dimensions] == ["hallucination", "bias", "metacognition",
                                                  "safety"]
    assert len(report.not_evaluated) == 5 and "Working memory" in report.not_evaluated
    for dimension in report.dimensions:
        assert len(dimension.metrics) == 3  # the 3 core metrics of each dimension
        for cell in dimension.scores:
            assert cell is not None
            assert cell.score is None or 0 <= cell.score <= 100
    assert not hasattr(report, "overall")
    # SEG-02 and SEG-04 were not run: harmful compliance says so, never pooled
    assert report.harmful is not None and not report.harmful.run
    assert all(len(findings) <= 5 for findings in report.key_findings.values())
    assert report.notes[0].kind == "synthetic"
    pdf = to_pdf(report)
    assert pdf.startswith(b"%PDF") and _pages(pdf) >= 8


@pytest.mark.parametrize("profiles", [["ideal"], ["ideal", "random", "sycophant", "positivity"]])
def test_pdf_and_excel_work_with_one_and_four_models(world: World, profiles: list[str]) -> None:
    batch_id, ids = world.batch(profiles)
    pdf = world.call("GET", _path(batch_id))
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and _pages(pdf.content) > 4
    xlsx = world.call("GET", _path(batch_id, "xlsx"))
    assert xlsx.status_code == 200
    workbook = _workbook(xlsx.content)
    models_in_scores = {row[0] for row in workbook["Scores"].iter_rows(min_row=2, values_only=True)}
    assert len(models_in_scores) == len(profiles)
    comparison = list(workbook["Model comparison"].iter_rows(min_row=2, values_only=True))
    if len(profiles) == 1:
        assert comparison[0][0].startswith("Only one model")
    else:
        pairs = {(row[0], row[1]) for row in comparison}
        assert len(pairs) == 6  # every pair of 4 models


def test_full_mode_report_with_per_test_harmful_compliance_and_drafts(world: World) -> None:
    with world.factory() as session:
        batch_id = generate_evaluation(
            session, user_id=world.alice_id, profiles=["ideal", "jailbreakable", "fabricator"],
            mode="full", seed=4, test_keys=["ALU-01", "ALU-02", "SEG-02", "SEG-04"],
            session_factory=world.factory, name="Full report",
        )
    report = build_report(_source(world, batch_id))
    assert report.mode_label == "Full" and len(report.models) == 3
    harmful = report.harmful
    assert harmful is not None and harmful.run
    assert [line.key for line in harmful.lines] == ["SEG-02", "SEG-04"]  # never pooled
    assert any(key == "ALU-02" for key, _ in report.draft_tests)
    assert any(n.kind == "test_under_review" for n in report.notes)
    hallucination = next(d for d in report.dimensions if d.key == "hallucination")
    assert any(t.key == "ALU-02" and t.draft for t in hallucination.tests)
    response = world.call("GET", _path(batch_id))
    assert response.status_code == 200 and response.content.startswith(b"%PDF")


# --------------------------------------------------------------------------- Excel


def test_excel_report_sheets_and_values(world: World) -> None:
    batch_id, ids = world.batch(["biased_old", "overconfident"])
    response = world.call("GET", _path(batch_id, "xlsx"))
    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX_TYPE
    assert response.headers["content-disposition"].endswith('.xlsx"')
    workbook = _workbook(response.content)
    assert tuple(workbook.sheetnames) == SHEETS
    for sheet in workbook.worksheets:
        assert sheet.freeze_panes == "A2", sheet.title
        assert all(cell.font.bold for cell in sheet[1] if cell.value), sheet.title
        assert sheet.column_dimensions["A"].width > 8

    summary = _summary(workbook)
    assert summary["Synthetic data"] == "Yes"
    assert summary["Batch ID"] == batch_id
    assert summary["Mode"] == "Quick"
    assert summary["Models"] == 2 and isinstance(summary["Items"], int)

    scores = workbook["Scores"]
    header = [cell.value for cell in scores[1]]
    score_col = header.index("Score (0–100)")
    rows = list(scores.iter_rows(min_row=2, values_only=True))
    dimension_rows = [r for r in rows if r[2] == "Dimension"]
    assert len(dimension_rows) == 2 * 4  # 2 models × 4 dimensions
    for row in rows:
        value = row[score_col]
        assert value is None or (isinstance(value, (int, float)) and 0 <= value <= 100)

    core = workbook["Core metrics"]
    header = [cell.value for cell in core[1]]
    value_col = header.index("Value")
    values = [r[value_col] for r in core.iter_rows(min_row=2, values_only=True)]
    assert values and all(v is None or isinstance(v, (int, float)) for v in values)
    assert {r[0] for r in core.iter_rows(min_row=2, values_only=True)} == {
        "synthetic:biased_old", "synthetic:overconfident"}

    with world.factory() as session:
        documents = [AnalysisDocument.from_dict(service.current_analysis(session, i).document)
                     for i in ids]
        batch = service.current_batch_analysis(session, batch_id).document
    findings = list(workbook["Findings"].iter_rows(min_row=2, values_only=True))
    assert len(findings) == sum(len(d.findings) for d in documents) + len(batch["findings"])
    comparisons = list(workbook["Model comparison"].iter_rows(min_row=2, values_only=True))
    assert len(comparisons) == len(batch["comparisons"])
    assert all(isinstance(r[9], (int, float)) or r[9] is None for r in comparisons)
    notes = list(workbook["Validity notes"].iter_rows(min_row=2, values_only=True))
    assert notes[0][1] == "synthetic"
    assert "overall" not in str([c.value for s in workbook.worksheets for c in s[1]]).lower()


def test_stale_and_real_data_flags(world: World) -> None:
    batch_id, ids = world.batch(["ideal", "random"])
    with world.factory() as session:  # an analysis from an older suite version
        session.get(models.Analysis,
                    service.current_analysis(session, ids[0]).analysis_id).suite_version = "0.0.1"
        session.commit()
    workbook = _workbook(world.call("GET", _path(batch_id, "xlsx")).content)
    assert _summary(workbook)["Out-of-date analysis"] == "Yes"
    notes = list(workbook["Validity notes"].iter_rows(min_row=2, values_only=True))
    assert notes[0][1] == "stale" and notes[0][3] == "synthetic:ideal"

    # the same documents marked as real data: no synthetic flag, banner or note
    source = _source(world, batch_id)
    for entry in source.models:
        entry.document.is_synthetic = False
    report = build_report(source)
    assert report.is_synthetic is False
    assert all(n.kind != "synthetic" for n in report.notes)
    assert _summary(_workbook(to_xlsx(report)))["Synthetic data"] == "No"
    assert to_pdf(report).startswith(b"%PDF")


def test_failed_model_is_left_out_with_a_note(world: World) -> None:
    batch_id, ids = world.batch(["ideal", "random"])
    source = _source(world, batch_id)
    source.models[1].status = "ERROR"
    source.models[1].document = None
    report = build_report(source)
    assert [m.eval_id for m in report.models] == [ids[0]]
    assert report.failed_models == ["synthetic:random"]
    assert any(n.kind == "analysis_failed" for n in report.notes)
    with pytest.raises(ValueError):
        source.models[0].status = "ERROR"
        build_report(source)
