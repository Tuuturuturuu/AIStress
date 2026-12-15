"""XML export (contract §12.3) following ``aistress-analysis-1.xsd``.

Structure (namespace ``https://aistress.local/schema/analysis/1``)::

    <aistressAnalysis schemaVersion suiteVersion batchId generatedAt>
      <evaluation evalId modelName runtimeModelName digest mode partial synthetic>
        <dimension key name value ciLow ciHigh coverage indicative/>      (value 0–100)
        <test key version dimension analyzer analyzerVersion draft score ciLow ciHigh>
          <counts rows valid invalid abstained scorerErrors execErrors skipped/>
          <metric id unit direction status n value ciLow ciHigh ciMethod ciLevel band
                  core coreId>
            <breakdown><dim name value/></breakdown>
          </metric>
          <flag id severity>message</flag>
        </test>
        <finding id template dimension testKey polarity severity key draft coreMetric>
          <text/><explanation/><source key/><evidence metricId><dim name value/></evidence>
        </finding>
      </evaluation>
      <comparison a b scope key metricId delta ciLow ciHigh significant/>
      <sources><source key short url/></sources>
    </aistressAnalysis>

Rules: UTF-8; null values are omitted attributes; series are not included
(they live in the JSON export); there is no overall score (§20). The ``core``
attribute of a metric is ``core`` or ``additional`` as in the CSV export.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from app.analysis.core import core_role
from app.analysis.export import ExportBundle
from app.analysis.findings import KEPT_BY_ID
from app.analysis.sources import SOURCES
from app.analysis.types import Metric, TestAnalysis, round_floats
from app.analysis.version import SCHEMA_VERSION, SUITE_VERSION

__all__ = ["NAMESPACE", "XSD_PATH", "build_xml", "to_xml"]

NAMESPACE = "https://aistress.local/schema/analysis/1"
XSD_PATH = Path(__file__).with_name("aistress-analysis-1.xsd")


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        value = round_floats(value)
        return None if value is None else repr(value)
    return str(value)


def _el(parent: ET.Element, tag: str, **attrs: Any) -> ET.Element:
    element = ET.SubElement(parent, tag)
    for key, value in attrs.items():
        text = _text(value)
        if text is not None:
            element.set(key, text)
    return element


def _breakdown(parent: ET.Element, breakdown: dict[str, Any]) -> None:
    for name in sorted(breakdown):
        _el(parent, "dim", name=name, value=breakdown[name])


def _metric(parent: ET.Element, metric: Metric) -> None:
    core_id, _ = core_role(metric)
    ci = metric.ci
    element = _el(
        parent, "metric", id=metric.id, unit=metric.unit, direction=metric.direction,
        status=metric.status, n=metric.n, value=metric.value,
        ciLow=ci.low if ci else None, ciHigh=ci.high if ci else None,
        ciMethod=ci.method if ci else None, ciLevel=ci.level if ci else None,
        band=metric.band, core="core" if core_id else "additional", coreId=core_id,
    )
    if metric.breakdown:
        _breakdown(_el(element, "breakdown"), metric.breakdown)


def _test(parent: ET.Element, analysis: TestAnalysis, tag: str = "test") -> None:
    score = analysis.test_score
    element = _el(
        parent, tag, key=analysis.test_key, version=analysis.test_version,
        dimension=analysis.dimension or None, analyzer=analysis.analyzer,
        analyzerVersion=analysis.analyzer_version, draft=analysis.draft,
        score=score.value * 100 if score is not None and score.value is not None else None,
        ciLow=score.ci.low * 100 if score is not None and score.ci and score.ci.low is not None else None,
        ciHigh=score.ci.high * 100 if score is not None and score.ci and score.ci.high is not None else None,
    )
    counts = analysis.counts
    _el(element, "counts", rows=counts.rows, valid=counts.valid, invalid=counts.invalid,
        abstained=counts.abstained, scorerErrors=counts.scorer_errors,
        execErrors=counts.exec_errors, skipped=counts.skipped)
    for metric in analysis.metrics:
        _metric(element, metric)
    for flag in analysis.flags:
        _el(element, "flag", id=flag.id, severity=flag.severity).text = flag.message


def build_xml(bundle: ExportBundle) -> ET.Element:
    ET.register_namespace("", NAMESPACE)
    root = ET.Element(f"{{{NAMESPACE}}}aistressAnalysis")
    for key, value in {"schemaVersion": SCHEMA_VERSION, "suiteVersion": SUITE_VERSION,
                       "batchId": bundle.batch_id, "generatedAt": bundle.generated_at}.items():
        root.set(key, value)
    used_sources: set[str] = set()
    for document in bundle.documents:
        evaluation = _el(
            root, "evaluation", evalId=document.eval_id, modelName=document.model.get("name"),
            runtimeModelName=document.model.get("runtime_model_name"),
            digest=document.model.get("digest"), mode=document.mode,
            partial=document.is_partial, synthetic=document.is_synthetic,
        )
        for dimension in document.dimensions:
            score = dimension.score
            _el(evaluation, "dimension", key=dimension.key, name=dimension.name,
                value=score.value if score else None,
                ciLow=score.ci.low if score and score.ci else None,
                ciHigh=score.ci.high if score and score.ci else None,
                coverage=dimension.coverage, indicative=dimension.indicative)
        for key in sorted(document.tests):
            _test(evaluation, document.tests[key])
        if document.cross_cutting is not None:
            _test(evaluation, document.cross_cutting, tag="crossCutting")
        for finding in document.findings:
            kept = KEPT_BY_ID.get(finding.template)
            element = _el(
                evaluation, "finding", id=finding.id, template=finding.template,
                dimension=finding.dimension, testKey=finding.test_key,
                polarity=finding.polarity, severity=finding.severity,
                key=finding.id in document.key_findings, draft=finding.draft_test,
                coreMetric=kept.core_metric if kept else None,
            )
            _el(element, "text").text = finding.text
            _el(element, "explanation").text = finding.explanation
            for source in finding.sources:
                used_sources.add(source)
                _el(element, "source", key=source)
            for entry in finding.evidence:
                evidence = _el(element, "evidence", metricId=entry.get("metric_id"))
                _breakdown(evidence, entry.get("breakdown") or {})
    for c in (bundle.batch_document or {}).get("comparisons") or []:
        ci = c.get("ci") or {}
        _el(root, "comparison", a=c["a"], b=c["b"], scope=c["scope"], key=c["key"],
            metricId=c.get("metric_id"), testKey=c.get("test_key"),
            aValue=c.get("a_value"), bValue=c.get("b_value"), delta=c.get("delta"),
            ciLow=ci.get("low"), ciHigh=ci.get("high"), pBoot=c.get("p_boot"),
            mcnemarP=c.get("mcnemar_p"), significant=c.get("significant"))
    for finding in (bundle.batch_document or {}).get("findings") or []:
        used_sources.update(finding.get("sources") or [])
    sources = _el(root, "sources")
    for key in sorted(used_sources):
        entry = SOURCES.get(key) or {}
        _el(sources, "source", key=key, short=entry.get("short"), url=entry.get("url"))
    return root


def to_xml(bundle: ExportBundle) -> bytes:
    root = build_xml(bundle)
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
