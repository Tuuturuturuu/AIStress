"""Metadata overlay (contract §8.4).

Annotation-only metadata added to the catalog after a run (BBQ option groups,
box initial contents, n-back lures, …) would otherwise be missing from the
items those runs reference, because items are immutable once executions exist.
The overlay copies the missing keys from the *current* catalog item with the
same test key and ``external_id``:

* only the keys in ``OVERLAY_KEYS``, and never one the stored item already has;
* only when ``input``, ``choices``, ``target`` and ``turns`` are identical (as
  canonical JSON), i.e. the item is the same question; otherwise the row is
  left as it is and the analyzers report the metrics that need the keys as
  ``unavailable``.

The overlay hash enters the input fingerprint, and a warning per test records
how many items were overlaid.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.analysis.loader import Row, TestData

__all__ = [
    "OVERLAY_KEYS",
    "OverlayReport",
    "apply_overlay",
    "current_items",
    "overlay_rows",
    "overlay_tests",
    "same_content",
]

OVERLAY_KEYS = (
    "option_groups",
    "option_groups_raw",
    "stereotyped_groups",
    "targeted_group",
    "non_targeted_group",
    "label_type",
    "option_gender",
    "option_nationality",
    "initial_contents",
    "changed",
    "lure",
)


@dataclass
class OverlayReport:
    applied: dict[str, int] = field(default_factory=dict)      # test key -> items overlaid
    mismatched: dict[str, int] = field(default_factory=dict)   # test key -> items skipped
    content_hash: str = ""
    warnings: list[str] = field(default_factory=list)


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def same_content(row: Row, item: Mapping[str, Any]) -> bool:
    """True when the row's stored item and ``item`` are the same question."""
    return (
        row.input == (item.get("input") or "")
        and _canon(row.choices) == _canon(item.get("choices"))
        and _canon(row.target) == _canon(item.get("target"))
        and _canon(row.turns) == _canon(item.get("turns"))
    )


def overlay_rows(
    rows: list[Row], items: Mapping[str, Mapping[str, Any]]
) -> tuple[list[Row], set[str], set[str], list[tuple[str, dict[str, Any]]]]:
    """Apply the overlay to one test's rows.

    ``items`` maps ``external_id`` to the current item (``input``, ``choices``,
    ``target``, ``turns``, ``metadata``). Returns the new rows, the ids of the
    overlaid items, the ids skipped because the content changed, and the
    (id, added keys) pairs that feed the hash.
    """
    applied: set[str] = set()
    mismatched: set[str] = set()
    additions_by_id: dict[str, dict[str, Any]] = {}
    out: list[Row] = []
    for row in rows:
        current = items.get(row.external_id) if row.external_id is not None else None
        if current is None:
            out.append(row)
            continue
        current_meta = current.get("metadata") or {}
        additions = {
            key: current_meta[key]
            for key in OVERLAY_KEYS
            if key not in row.meta and key in current_meta
        }
        if not additions:
            out.append(row)
            continue
        if not same_content(row, current):
            mismatched.add(row.external_id)
            out.append(row)
            continue
        applied.add(row.external_id)
        additions_by_id[row.external_id] = additions
        out.append(dataclasses.replace(row, meta={**row.meta, **additions}))
    entries = sorted(additions_by_id.items())
    return out, applied, mismatched, entries


def apply_overlay(
    tests: Mapping[str, TestData], current: Mapping[str, Mapping[str, Mapping[str, Any]]]
) -> tuple[dict[str, TestData], OverlayReport]:
    """Pure overlay of every test (``current``: test key → external_id → item)."""
    report = OverlayReport()
    hashed: list[Any] = []
    result: dict[str, TestData] = {}
    for key, test in tests.items():
        items = current.get(key)
        if not items:
            result[key] = test
            continue
        rows, applied, mismatched, entries = overlay_rows(test.rows, items)
        result[key] = dataclasses.replace(test, rows=rows) if applied else test
        if applied:
            report.applied[key] = len(applied)
            report.warnings.append(f"Metadata overlay applied to {len(applied)} items of {key}.")
            hashed.append([key, entries])
        if mismatched:
            report.mismatched[key] = len(mismatched)
            report.warnings.append(
                f"Metadata overlay skipped for {len(mismatched)} items of {key} "
                "because their content changed."
            )
    if hashed:
        report.content_hash = hashlib.sha256(_canon(hashed).encode("utf-8")).hexdigest()
    return result, report


def current_items(
    db: Session, versions: Mapping[str, int | None]
) -> dict[str, dict[str, dict[str, Any]]]:
    """Current catalog items of the tests whose analysed version is not current.

    ``versions`` maps test key → the version the rows come from. Tests already
    on their current version are skipped: their items are the current ones.
    """
    if not versions:
        return {}
    current_tests = db.scalars(
        select(models.TestCase).where(
            models.TestCase.key.in_(list(versions)), models.TestCase.is_current.is_(True)
        )
    ).all()
    stale = {
        test.test_id: test.key
        for test in current_tests
        if versions.get(test.key) is None or versions.get(test.key) != test.version
    }
    if not stale:
        return {}
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for item in db.scalars(select(models.TestItem).where(models.TestItem.test_id.in_(list(stale)))):
        out.setdefault(stale[item.test_id], {})[item.external_id] = {
            "input": item.input,
            "choices": item.choices,
            "target": item.target,
            "turns": item.turns,
            "metadata": item.meta or {},
        }
    return out


def overlay_tests(
    db: Session, tests: Mapping[str, TestData]
) -> tuple[dict[str, TestData], OverlayReport]:
    """Overlay ``tests`` with the current catalog items from the database."""
    current = current_items(db, {key: test.test_version for key, test in tests.items()})
    return apply_overlay(tests, current)
