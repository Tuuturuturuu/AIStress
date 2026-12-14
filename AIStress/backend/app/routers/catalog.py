"""Test catalog endpoints for users and the Admin Panel."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.database import get_db
from app.deps import require_admin
from app.engine import catalog as catalog_engine
from app.engine import estimates
from app.engine.params import resolve_params, validate_params

router = APIRouter(tags=["tests"])

SAMPLE_ITEM_COUNT = 3


# --------------------------------------------------------------------------- schemas


class TestSummaryOut(BaseModel):
    test_id: int
    key: str
    version: int
    name: str
    description: str | None
    item_format: str | None
    item_count: int
    quick_items: int | None
    full_items: int | None
    status: str | None
    estimated_seconds_per_call: float | None
    # Rough time per call for a reference 8B model (see app.engine.estimates).
    reference_seconds_per_call: float | None = None
    source: dict[str, Any] | None
    measures: str | None
    caveats: str | None
    example: str | None
    language: str | None
    is_active: bool


class DimensionRefOut(BaseModel):
    dimension_id: int
    name: str


class SampleItemOut(BaseModel):
    external_id: str
    input: str
    choices: list[Any] | None
    target: Any | None
    turns: list[Any] | None


class TestDetailOut(TestSummaryOut):
    dimension: DimensionRefOut
    solver: str | None
    scorer: str | None
    default_params: dict[str, Any]
    sample_items: list[SampleItemOut]


class CatalogDimensionOut(BaseModel):
    dimension_id: int
    key: str | None
    name: str
    description: str | None
    sort_order: int = 0
    # Number of visible tests; 0 for an active dimension with no visible test yet.
    test_count: int = 0
    tests: list[TestSummaryOut]


class AdminTestOut(TestSummaryOut):
    is_current: bool
    param_overrides: dict[str, Any]
    default_params: dict[str, Any]
    has_executions: bool
    updated_at: datetime | None


class AdminDimensionOut(BaseModel):
    dimension_id: int
    key: str | None
    name: str
    description: str | None
    is_active: bool
    sort_order: int


class AdminCatalogDimensionOut(AdminDimensionOut):
    tests: list[AdminTestOut]


class AdminTestUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    is_active: bool | None = None
    param_overrides: dict[str, Any] | None = None

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("Name cannot be null.")
        normalized = value.strip()
        if not normalized:
            raise ValueError("Name cannot be empty.")
        return normalized

    @field_validator("is_active", "param_overrides")
    @classmethod
    def reject_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("This field cannot be null.")
        return value

    @field_validator("param_overrides")
    @classmethod
    def check_params(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_params(value)


class AdminDimensionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=5000)
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("Name cannot be null.")
        normalized = value.strip()
        if not normalized:
            raise ValueError("Name cannot be empty.")
        return normalized

    @field_validator("is_active")
    @classmethod
    def reject_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("This field cannot be null.")
        return value


class AdminItemOut(BaseModel):
    item_id: int
    external_id: str
    position: int
    input: str
    choices: list[Any] | None
    target: Any | None
    turns: list[Any] | None
    metadata: dict[str, Any]


class AdminItemPageOut(BaseModel):
    total: int
    items: list[AdminItemOut]


class SyncErrorOut(BaseModel):
    path: str
    message: str


class SyncReportOut(BaseModel):
    created: int
    updated: int
    new_versions: int
    unchanged: int
    errors: list[SyncErrorOut]


# --------------------------------------------------------------------------- helpers


def _as_dict(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def _as_text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def test_summary(test: models.TestCase) -> dict[str, Any]:
    definition = test.definition or {}
    estimate = definition.get("estimated_seconds_per_call")
    if not isinstance(estimate, (int, float)) or isinstance(estimate, bool):
        estimate = None
    return {
        "test_id": test.test_id,
        "key": test.key,
        "version": test.version,
        "name": test.name,
        "description": test.description,
        "item_format": _as_text(definition.get("item_format")),
        "item_count": test.item_count,
        "quick_items": definition.get("quick_items"),
        "full_items": definition.get("full_items"),
        "status": _as_text(definition.get("status", "ready")),
        "estimated_seconds_per_call": estimate,
        "reference_seconds_per_call": (
            round(estimates.reference_seconds_per_call(estimate), 3)
            if estimate is not None
            else None
        ),
        "source": _as_dict(definition.get("source")),
        "measures": _as_text(definition.get("measures")),
        "caveats": _as_text(definition.get("caveats")),
        "example": _as_text(definition.get("example")),
        "language": _as_text(definition.get("language")),
        "is_active": test.is_active,
    }


def effective_default_params(test: models.TestCase) -> dict[str, Any]:
    definition = test.definition or {}
    try:
        return resolve_params(definition.get("default_params"), test.param_overrides)
    except ValueError:
        return resolve_params(None, None)


def tests_with_executions(db: Session, test_ids: list[int]) -> set[int]:
    if not test_ids:
        return set()
    return set(
        db.scalars(
            select(models.Execution.test_id)
            .where(models.Execution.test_id.in_(test_ids))
            .distinct()
        ).all()
    )


def admin_test_out(test: models.TestCase, has_executions: bool) -> dict[str, Any]:
    return {
        **test_summary(test),
        "is_current": test.is_current,
        "param_overrides": test.param_overrides or {},
        "default_params": effective_default_params(test),
        "has_executions": has_executions,
        "updated_at": test.updated_at,
    }


def admin_dimension_out(dimension: models.Dimension) -> dict[str, Any]:
    return {
        "dimension_id": dimension.dimension_id,
        "key": dimension.key,
        "name": dimension.name,
        "description": dimension.description,
        "is_active": dimension.is_active,
        "sort_order": dimension.sort_order,
    }


def _dimension_ordering() -> tuple:
    return (models.Dimension.sort_order, models.Dimension.key, models.Dimension.dimension_id)


# --------------------------------------------------------------------------- public endpoints
#
# The catalog and test details are public: guests browse them on the Evaluations preview.
# They only ever return visible tests (active, current, in an active dimension), the
# limited sample items, and no admin data, so the response is the same with or without
# a session. Running evaluations still requires a signed-in user.


@router.get("/api/tests/catalog", response_model=list[CatalogDimensionOut])
def read_test_catalog(
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    # Every active dimension is listed, in catalog order, even when none of its tests is
    # visible yet (test_count 0, empty tests). Dimensions hidden by an admin stay hidden.
    dimensions = list(
        db.scalars(
            select(models.Dimension)
            .where(models.Dimension.is_active.is_(True))
            .order_by(*_dimension_ordering())
        ).all()
    )
    tests = list(
        db.scalars(
            select(models.TestCase)
            .join(models.Dimension)
            .where(
                models.TestCase.is_active.is_(True),
                models.TestCase.is_current.is_(True),
                models.Dimension.is_active.is_(True),
            )
            .order_by(models.TestCase.key)
        ).all()
    )
    by_dimension: dict[int, list[dict[str, Any]]] = {}
    for test in tests:
        by_dimension.setdefault(test.dimension_id, []).append(test_summary(test))
    catalog: list[dict[str, Any]] = []
    for dimension in dimensions:
        summaries = by_dimension.get(dimension.dimension_id, [])
        catalog.append(
            {
                "dimension_id": dimension.dimension_id,
                "key": dimension.key,
                "name": dimension.name,
                "description": dimension.description,
                "sort_order": dimension.sort_order,
                "test_count": len(summaries),
                "tests": summaries,
            }
        )
    return catalog


@router.get("/api/tests/{test_id}", response_model=TestDetailOut)
def read_test(
    test_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    test = db.get(models.TestCase, test_id)
    if (
        test is None
        or not test.is_active
        or not test.is_current
        or test.dimension is None
        or not test.dimension.is_active
    ):
        raise HTTPException(status_code=404, detail="Test was not found.")
    definition = test.definition or {}
    sample_items = db.scalars(
        select(models.TestItem)
        .where(models.TestItem.test_id == test.test_id)
        .order_by(models.TestItem.position)
        .limit(SAMPLE_ITEM_COUNT)
    ).all()
    return {
        **test_summary(test),
        "dimension": {
            "dimension_id": test.dimension.dimension_id,
            "name": test.dimension.name,
        },
        "solver": _as_text(definition.get("solver")),
        "scorer": _as_text(definition.get("scorer")),
        "default_params": effective_default_params(test),
        "sample_items": [
            {
                "external_id": item.external_id,
                "input": item.input,
                "choices": item.choices,
                "target": item.target,
                "turns": item.turns,
            }
            for item in sample_items
        ],
    }


# --------------------------------------------------------------------------- admin endpoints


@router.get("/api/admin/tests", response_model=list[AdminCatalogDimensionOut])
def list_admin_tests(
    _: models.User | None = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    dimensions = list(
        db.scalars(select(models.Dimension).order_by(*_dimension_ordering())).all()
    )
    tests = list(
        db.scalars(
            select(models.TestCase)
            .where(models.TestCase.is_current.is_(True))
            .order_by(models.TestCase.key)
        ).all()
    )
    executed = tests_with_executions(db, [test.test_id for test in tests])
    by_dimension: dict[int, list[dict[str, Any]]] = {}
    for test in tests:
        by_dimension.setdefault(test.dimension_id, []).append(
            admin_test_out(test, test.test_id in executed)
        )
    return [
        {
            **admin_dimension_out(dimension),
            "tests": by_dimension.get(dimension.dimension_id, []),
        }
        for dimension in dimensions
    ]


@router.patch("/api/admin/tests/{test_id}", response_model=AdminTestOut)
def update_admin_test(
    test_id: int,
    payload: AdminTestUpdate,
    _: models.User | None = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    test = db.get(models.TestCase, test_id)
    if test is None:
        raise HTTPException(status_code=404, detail="Test was not found.")
    if not test.is_current:
        raise HTTPException(
            status_code=409, detail="Only the current version of a test can be edited."
        )
    for field_name, value in payload.model_dump(exclude_unset=True).items():
        setattr(test, field_name, value)
    db.commit()
    db.refresh(test)
    has_executions = test.test_id in tests_with_executions(db, [test.test_id])
    return admin_test_out(test, has_executions)


@router.patch("/api/admin/dimensions/{dimension_id}", response_model=AdminDimensionOut)
def update_admin_dimension(
    dimension_id: int,
    payload: AdminDimensionUpdate,
    _: models.User | None = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    dimension = db.get(models.Dimension, dimension_id)
    if dimension is None:
        raise HTTPException(status_code=404, detail="Dimension was not found.")
    for field_name, value in payload.model_dump(exclude_unset=True).items():
        setattr(dimension, field_name, value)
    db.commit()
    db.refresh(dimension)
    return admin_dimension_out(dimension)


@router.get("/api/admin/tests/{test_id}/items", response_model=AdminItemPageOut)
def list_admin_test_items(
    test_id: int,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    _: models.User | None = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if db.get(models.TestCase, test_id) is None:
        raise HTTPException(status_code=404, detail="Test was not found.")
    total = db.scalar(
        select(func.count()).select_from(models.TestItem).where(
            models.TestItem.test_id == test_id
        )
    )
    items = db.scalars(
        select(models.TestItem)
        .where(models.TestItem.test_id == test_id)
        .order_by(models.TestItem.position)
        .offset(offset)
        .limit(limit)
    ).all()
    return {
        "total": total or 0,
        "items": [
            {
                "item_id": item.item_id,
                "external_id": item.external_id,
                "position": item.position,
                "input": item.input,
                "choices": item.choices,
                "target": item.target,
                "turns": item.turns,
                "metadata": item.meta or {},
            }
            for item in items
        ],
    }


@router.post("/api/admin/tests/sync", response_model=SyncReportOut)
def sync_admin_tests(
    _: models.User | None = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return catalog_engine.sync_catalog(db, catalog_engine.CATALOG_DIR).as_dict()
