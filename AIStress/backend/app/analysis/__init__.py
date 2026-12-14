"""Milestone 5 analysis: per-model and model-vs-model statistics over evaluation results.

``run_evaluation_analysis`` and ``run_batch_analysis`` live in ``service.py``
(integration stream); they are resolved lazily so this package imports cleanly
before that module exists.
"""

from __future__ import annotations

from typing import Any

from app.analysis.version import SCHEMA_VERSION, SUITE_VERSION

__all__ = ["SCHEMA_VERSION", "SUITE_VERSION", "run_batch_analysis", "run_evaluation_analysis"]


def __getattr__(name: str) -> Any:
    if name in {"run_evaluation_analysis", "run_batch_analysis"}:
        from app.analysis import service  # noqa: PLC0415 - optional, added by a later stream

        return getattr(service, name)
    raise AttributeError(f"module 'app.analysis' has no attribute {name!r}")
