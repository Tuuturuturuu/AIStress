"""Analysis API and exports (contract §11, §12, §21): ownership, lazy GETs,
recompute, comparisons and the JSON/CSV/XML downloads."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import xml.etree.ElementTree as ET
from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import main, models
from app.analysis import service
from app.analysis.export.csv_export import (
    COMPARISON_COLUMNS,
    FINDING_COLUMNS,
    METRIC_COLUMNS,
    metric_rows,
)
from app.analysis.export.xml_export import NAMESPACE, XSD_PATH
from app.analysis.synthetic.generate import generate_evaluation
from app.analysis.types import AnalysisDocument
from app.auth import create_session_token
from app.database import Base, get_db
from app.engine.catalog import sync_catalog

KEYS = ["ALU-01", "SES-03", "MET-01", "SEG-01"]


class World:
    def __init__(self, factory: sessionmaker, db: Session) -> None:
        self.factory = factory
        self.db = db
        with factory() as session:
            sync_catalog(session)
            alice = models.User(name="Alice", email="alice@example.com", password_hash="x")
            bob = models.User(name="Bob", email="bob@example.com", password_hash="x")
            session.add_all([alice, bob])
            session.commit()
            self.alice_id, self.bob_id = alice.user_id, bob.user_id
        self.alice = create_session_token(self.alice_id)
        self.bob = create_session_token(self.bob_id)

    def batch(self, profiles: list[str], *, analyze: bool = True) -> tuple[str, list[int]]:
        with self.factory() as session:
            batch_id = generate_evaluation(
                session, user_id=self.alice_id, profiles=profiles, mode="quick", seed=3,
                test_keys=KEYS, session_factory=self.factory, run_analysis=analyze,
                name="Results demo",
            )
            ids = list(session.scalars(select(models.Evaluation.eval_id).where(
                models.Evaluation.batch_id == batch_id).order_by(models.Evaluation.eval_id)))
        return batch_id, ids

    def call(self, method: str, path: str, *, cookie: str | None = "alice",
             json_body: dict | None = None, headers: dict | None = None) -> httpx.Response:
        token = {"alice": self.alice, "bob": self.bob}.get(cookie or "")
        sent = dict(headers or {})
        if token:
            sent["Cookie"] = f"aistress_session={token}"

        async def send() -> httpx.Response:
            transport = httpx.ASGITransport(app=main.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
                return await c.request(method, path, json=json_body, headers=sent)

        self.db.expire_all()
        return asyncio.run(send())


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    monkeypatch.setenv("AUTH_SESSION_SECRET", "test-analysis-secret-0123456789012345678901")
    monkeypatch.setenv("AISTRESS_ANALYSIS_BOOTSTRAP", "30")
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    db = factory()

    def override() -> Iterator[Session]:
        yield db

    main.app.dependency_overrides[get_db] = override
    try:
        yield World(factory, db)
    finally:
        main.app.dependency_overrides.pop(get_db, None)
        db.close()
        engine.dispose()


@pytest.fixture
def analyzed(world: World) -> tuple[World, str, list[int]]:
    batch_id, ids = world.batch(["biased_old", "overconfident"])
    return world, batch_id, ids


# --------------------------------------------------------------------------- access


def test_only_the_owner_can_read_and_lazy_gets_say_pending(world: World) -> None:
    batch_id, [eval_id] = world.batch(["ideal"], analyze=False)
    base = f"/api/evaluations/{batch_id}/analysis"
    for path in [base, f"{base}/{eval_id}", f"{base}/compare", f"{base}/export",
                 f"{base}/{eval_id}/tests/ALU-01", f"{base}/{eval_id}/document"]:
        assert world.call("GET", path, cookie="bob").status_code == 404, path
        assert world.call("GET", path, cookie=None).status_code == 401, path
        response = world.call("GET", path)
        assert response.status_code == 404, path
        assert response.json() == {"detail": "Analysis is not available yet.",
                                   "status": "PENDIENTE"}
    assert world.call("POST", f"{base}/recompute", cookie="bob").status_code == 404
    detail = world.call("GET", f"/api/evaluations/{batch_id}").json()
    assert detail["is_synthetic"] is True
    assert detail["evaluations"][0]["analysis_status"] == "none"
    assert detail["evaluations"][0]["is_synthetic"] is True


def _list_entry(world: World, batch_id: str) -> dict:
    return next(b for b in world.call("GET", "/api/evaluations").json()
                if b["batch_id"] == batch_id)


def test_pending_analysis_is_told_apart_from_never_analyzed(world: World) -> None:
    batch_id, [eval_id] = world.batch(["ideal"], analyze=False)
    entry = _list_entry(world, batch_id)
    assert entry["analysis_status"] == "none"
    assert entry["models"][0]["analysis_status"] == "none"

    assert service.mark_pending(world.factory, eval_id) is not None
    assert service.mark_pending(world.factory, eval_id) is None  # only once
    entry = _list_entry(world, batch_id)
    assert entry["analysis_status"] == "PENDIENTE"
    assert entry["models"][0]["analysis_status"] == "PENDIENTE"
    detail = world.call("GET", f"/api/evaluations/{batch_id}").json()
    assert detail["analysis_status"] == "PENDIENTE"
    assert detail["evaluations"][0]["analysis_status"] == "PENDIENTE"
    batch = world.call("GET", f"/api/evaluations/{batch_id}/analysis")
    assert batch.status_code == 200
    assert batch.json()["status"] == "PENDIENTE"
    assert batch.json()["evaluations"][0]["status"] == "PENDIENTE"
    one = world.call("GET", f"/api/evaluations/{batch_id}/analysis/{eval_id}").json()
    assert one["status"] == "PENDIENTE" and one["analysis_id"]
    assert world.call("GET", f"/api/evaluations/{batch_id}/analysis/export").status_code == 404

    world.call("POST", f"/api/evaluations/{batch_id}/analysis/recompute", json_body={})
    assert _list_entry(world, batch_id)["analysis_status"] == "TERMINADO"
    with world.factory() as session:  # the placeholder was replaced, not versioned
        rows = session.scalars(select(models.Analysis).where(
            models.Analysis.eval_id == eval_id)).all()
        assert [r.status.value for r in rows] == ["TERMINADO"]


# --------------------------------------------------------------------------- views


def test_batch_view_has_models_profile_and_comparisons(analyzed) -> None:
    world, batch_id, ids = analyzed
    response = world.call("GET", f"/api/evaluations/{batch_id}/analysis")
    assert response.status_code == 200
    body = response.json()
    assert "overall" not in response.text
    assert body["status"] == "TERMINADO" and body["comparison_status"] == "TERMINADO"
    assert body["is_synthetic"] is True and body["stale"] is False
    assert [e["eval_id"] for e in body["evaluations"]] == ids
    first = body["evaluations"][0]
    assert first["status"] == "TERMINADO" and first["evaluation_status"] == "TERMINADA"
    assert {d["key"] for d in first["dimensions"]} == {"hallucination", "bias", "metacognition",
                                                      "safety"}
    assert all(0 <= d["score"] <= 100 for d in first["dimensions"] if d["score"] is not None)
    profile = body["profile"]
    assert [m["eval_id"] for m in profile["models"]] == ids
    assert all(len(d["values"]) == 2 and len(d["ci"]) == 2 for d in profile["dimensions"])
    assert {c["scope"] for c in body["comparisons"]} >= {"test", "dimension"}
    assert body["error_message"] is None
    assert len(body["findings"]) <= 5 and body["findings_total"] >= len(body["findings"])
    # Quick mode with B = 30 rarely gives a significant difference: store one to check
    # the view (sources resolved to {key, short, url}, model-finding shape).
    with world.factory() as session:
        row = service.current_batch_analysis(session, batch_id)
        row.document = {**row.document, "findings": [{
            "id": f"F-CMP-DIM-bias-{ids[0]}-{ids[1]}", "template": "CMP_DIM",
            "dimension": "bias", "test_key": "DIM", "polarity": "neutral",
            "severity": "strong", "priority": 9.0, "text": "A scores higher than B on bias.",
            "explanation": "x", "sources": ["efron1979", "benjamini1995"],
            "evidence": [{"scope": "dimension", "key": "bias", "delta": 30.0}],
            "draft_test": False, "a": ids[0], "b": ids[1]}], "findings_total": 1}
        session.commit()
    body = world.call("GET", f"/api/evaluations/{batch_id}/analysis").json()
    assert len(body["findings"]) == 1 and body["findings_total"] == 1
    per_dimension: dict[str, int] = {}
    for finding in body["findings"]:
        assert finding["template"] == "CMP_DIM" and finding["test_key"] == "DIM"
        assert finding["severity"] in {"strong", "notable"} and finding["priority"] > 0
        assert finding["sources"][0]["short"] and finding["sources"][0]["key"] == "efron1979"
        assert finding["is_key"] is True and finding["draft_test"] is False
        per_dimension[finding["dimension"]] = per_dimension.get(finding["dimension"], 0) + 1
    assert max(per_dimension.values()) <= 2
    detail = world.call("GET", f"/api/evaluations/{batch_id}").json()
    assert [e["analysis_status"] for e in detail["evaluations"]] == ["TERMINADO", "TERMINADO"]
    assert detail["analysis_status"] == "TERMINADO"
    assert _list_entry(world, batch_id)["analysis_status"] == "TERMINADO"


def test_failed_comparison_has_a_top_level_error_message(analyzed, monkeypatch) -> None:
    world, batch_id, ids = analyzed

    def broken(*args, **kwargs):
        raise RuntimeError("comparison exploded")

    monkeypatch.setattr(service, "compute_batch_document", broken)
    world.call("POST", f"/api/evaluations/{batch_id}/analysis/recompute",
               json_body={"force": True})
    body = world.call("GET", f"/api/evaluations/{batch_id}/analysis").json()
    assert body["comparison_status"] == "ERROR"
    assert body["error_message"] == "RuntimeError: comparison exploded"
    assert body["status"] == "TERMINADO" and body["findings"] == []
    compare = world.call("GET", f"/api/evaluations/{batch_id}/analysis/compare").json()
    assert compare["status"] == "ERROR" and compare["comparisons"] == []
    assert compare["error_message"] == "RuntimeError: comparison exploded"


def test_evaluation_view_shows_core_metrics_findings_series_and_notes(analyzed) -> None:
    world, batch_id, ids = analyzed
    response = world.call("GET", f"/api/evaluations/{batch_id}/analysis/{ids[0]}")
    assert response.status_code == 200
    body = response.json()
    assert "overall" not in response.text
    assert body["is_synthetic"] is True and body["status"] == "TERMINADO"
    assert len(body["core_metrics"]) == 27
    statuses = {c["id"]: c["status"] for c in body["core_metrics"]}
    assert statuses["wm.span"] == "not_run" and statuses["bias.amb_bias_score"] == "ok"
    bias = next(c for c in body["core_metrics"] if c["id"] == "bias.amb_bias_score")
    value = bias["values"][0]
    assert value["test_key"] == "SES-03" and value["role"] == "primary"
    assert set(value["ci"]) == {"low", "high", "method", "level"}
    assert {"band", "flags", "draft_test", "status", "n"} <= set(value)
    dims = {d["key"]: d for d in body["dimensions"]}
    test = dims["bias"]["tests"][0]
    assert test["test_key"] == "SES-03" and test["name"] != "SES-03"
    assert 0 <= test["score"] <= 100 and len(test["ci"]) == 2
    for finding in body["findings"]:
        assert finding["core_metric"] and finding["sources"][0]["short"]
        assert finding["evidence"][0]["p_method"] in {"bootstrap", "binomial_exact"}
        assert isinstance(finding["draft_test"], bool)
    assert set(body["key_findings"]) <= {f["id"] for f in body["findings"]}
    assert any(s["id"] == "bbq.by_target_group" for s in body["series"])
    assert all(s["core_metrics"] or s.get("additional") for s in body["series"])
    assert body["validity_notes"][0]["kind"] == "synthetic"


def test_test_and_document_endpoints_mark_core_metrics(analyzed) -> None:
    world, batch_id, ids = analyzed
    base = f"/api/evaluations/{batch_id}/analysis/{ids[0]}"
    test = world.call("GET", f"{base}/tests/SES-03").json()
    groups = {m["core"] for m in test["metrics"]}
    assert groups == {"core", "additional"}
    assert any(m["core_id"] == "bias.group_direction" for m in test["metrics"])
    xcut = world.call("GET", f"{base}/tests/XCUT").json()
    assert any(m["id"] == "safety.tradeoff" and m["core"] == "additional" for m in xcut["metrics"])
    assert world.call("GET", f"{base}/tests/MEM-99").status_code == 404
    document = world.call("GET", f"{base}/document?include=findings").json()
    assert "overall" not in document
    assert all(t["metrics"] == [] and t["series"] == [] for t in document["tests"].values())
    full = world.call("GET", f"{base}/document").json()
    assert AnalysisDocument.from_dict(full).eval_id == ids[0]


def test_compare_filters_by_scope_and_pair(analyzed) -> None:
    world, batch_id, ids = analyzed
    body = world.call("GET", f"/api/evaluations/{batch_id}/analysis/compare?scope=dimension").json()
    assert body["comparisons"] and all(c["scope"] == "dimension" for c in body["comparisons"])
    filtered = world.call(
        "GET", f"/api/evaluations/{batch_id}/analysis/compare?a={ids[1]}&b={ids[0]}&scope=test"
    ).json()
    assert all({c["a"], c["b"]} == set(ids) for c in filtered["comparisons"])
    assert world.call("GET", f"/api/evaluations/{batch_id}/analysis/compare?scope=x").status_code == 422


# --------------------------------------------------------------------------- recompute


def test_recompute_refuses_running_evaluations_and_is_idempotent(analyzed) -> None:
    world, batch_id, ids = analyzed
    path = f"/api/evaluations/{batch_id}/analysis/recompute"
    with world.factory() as session:
        before = {i: service.current_analysis(session, i).analysis_id for i in ids}
    assert world.call("POST", path, json_body={}).status_code == 200
    with world.factory() as session:
        assert {i: service.current_analysis(session, i).analysis_id for i in ids} == before
    response = world.call("POST", path, json_body={"eval_ids": [ids[0]], "force": True})
    assert response.status_code == 200
    with world.factory() as session:
        assert service.current_analysis(session, ids[0]).analysis_id != before[ids[0]]
        assert service.current_analysis(session, ids[0]).triggered_by == "MANUAL"
        session.get(models.Evaluation, ids[1]).status = models.EvaluationStatus.EN_EJECUCION
        session.commit()
    response = world.call("POST", path, json_body={})
    assert response.status_code == 409
    assert response.json()["detail"] == "The evaluation is still running."
    assert world.call("POST", path, json_body={"eval_ids": [999]}).status_code == 404
    assert world.call("POST", path, json_body={"bogus": 1}).status_code == 422


def test_admin_backfill_needs_admin_rights(world: World, monkeypatch) -> None:
    batch_id, [eval_id] = world.batch(["ideal"], analyze=False)
    assert world.call("POST", "/api/admin/analyses/backfill").status_code in {401, 403}
    monkeypatch.setenv("ADMIN_PANEL_KEY", "admin-key-for-tests")
    response = world.call("POST", "/api/admin/analyses/backfill", cookie=None,
                          headers={"X-Admin-Key": "admin-key-for-tests"})
    assert response.status_code == 200
    assert response.json()["eval_ids"] == [eval_id] and response.json()["batches"] == 1
    stale = world.call("POST", "/api/admin/analyses/recompute-stale", cookie=None,
                       headers={"X-Admin-Key": "admin-key-for-tests"})
    assert stale.json() == {"recomputed": 0, "failed": 0}
    assert world.call("GET", f"/api/evaluations/{batch_id}/analysis").status_code == 200


# --------------------------------------------------------------------------- exports


def _csv(response: httpx.Response) -> list[list[str]]:
    return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))


def test_csv_exports_have_core_column_and_one_row_per_metric(analyzed) -> None:
    world, batch_id, ids = analyzed
    base = f"/api/evaluations/{batch_id}/analysis/export"
    response = world.call("GET", f"{base}?format=csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    short = batch_id.replace("-", "")[:8]
    assert response.headers["content-disposition"] == \
        f'attachment; filename="aistress-{short}-metrics.csv"'
    rows = _csv(response)
    assert rows[0] == METRIC_COLUMNS
    with world.factory() as session:
        documents = [AnalysisDocument.from_dict(service.current_analysis(session, i).document)
                     for i in ids]
    assert len(rows) - 1 == sum(len(metric_rows(d)) for d in documents)
    core = METRIC_COLUMNS.index("core")
    for eval_id in ids:
        groups = [r[core] for r in rows[1:] if r[1] == str(eval_id)]
        rank = {"score": 0, "core": 1, "additional": 2}
        assert [rank[g] for g in groups] == sorted(rank[g] for g in groups)
        assert {"score", "core", "additional"} == set(groups)
    assert not response.content.startswith(b"\xef\xbb\xbf")
    assert world.call("GET", f"{base}?format=csv&bom=1").content.startswith(b"\xef\xbb\xbf")

    findings = _csv(world.call("GET", f"{base}?format=csv&table=findings"))
    assert findings[0] == FINDING_COLUMNS
    assert len(findings) - 1 == sum(len(d.findings) for d in documents)
    comparisons = _csv(world.call("GET", f"{base}?format=csv&table=comparisons"))
    assert comparisons[0] == COMPARISON_COLUMNS and len(comparisons) > 1
    one = _csv(world.call("GET", f"{base}?format=csv&eval_id={ids[0]}"))
    assert {r[1] for r in one[1:]} == {str(ids[0])}


def test_json_export_round_trips_and_has_no_overall(analyzed) -> None:
    world, batch_id, ids = analyzed
    response = world.call("GET", f"/api/evaluations/{batch_id}/analysis/export?format=json")
    assert response.headers["content-type"].startswith("application/json")
    body = json.loads(response.content)
    assert body["export_schema"] == "aistress.analysis/1"
    assert body["batch_name"] == "[Synthetic] Results demo"
    assert len(body["core_metrics"]) == 27 and len(body["kept_templates"]) == 12
    assert [AnalysisDocument.from_dict(e).eval_id for e in body["evaluations"]] == ids
    assert all("overall" not in e for e in body["evaluations"])
    assert body["comparison"]["comparisons"]
    cited = {s for e in body["evaluations"] for f in e["findings"] for s in f["sources"]}
    assert cited <= set(body["sources"])


def _xsd_names() -> set[str]:
    xs = "{http://www.w3.org/2001/XMLSchema}"
    tree = ET.parse(XSD_PATH)
    return {el.get("name") for el in tree.iter(f"{xs}element")}


def test_xml_export_parses_and_follows_the_shipped_schema(analyzed) -> None:
    world, batch_id, ids = analyzed
    response = world.call("GET", f"/api/evaluations/{batch_id}/analysis/export?format=xml")
    assert response.headers["content-type"].startswith("application/xml")
    root = ET.fromstring(response.content)
    assert root.tag == f"{{{NAMESPACE}}}aistressAnalysis"
    assert root.get("batchId") == batch_id and root.get("suiteVersion")
    declared = _xsd_names()
    used = {element.tag.split("}")[1] for element in root.iter()}
    assert used <= declared, used - declared
    evaluations = root.findall(f"{{{NAMESPACE}}}evaluation")
    assert [int(e.get("evalId")) for e in evaluations] == ids
    assert root.find(f".//{{{NAMESPACE}}}overall") is None
    metrics = evaluations[0].findall(f".//{{{NAMESPACE}}}metric")
    assert {m.get("core") for m in metrics} == {"core", "additional"}
    assert evaluations[0].find(f"{{{NAMESPACE}}}crossCutting") is not None
    assert root.findall(f"{{{NAMESPACE}}}comparison")
