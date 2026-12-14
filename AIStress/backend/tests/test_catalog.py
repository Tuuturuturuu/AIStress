import asyncio
import json
from collections.abc import Iterator
from http.cookies import SimpleCookie
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import main, models
from app.database import Base, get_db
from app.engine import catalog as catalog_engine
from app.engine.params import DEFAULT_PARAMS, resolve_params, validate_params
from app.routers.catalog import SAMPLE_ITEM_COUNT

ADMIN_KEY = "a-test-admin-panel-key"


# --------------------------------------------------------------------------- fixtures


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def write_items(path: Path, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(item) for item in items) + "\n", encoding="utf-8")


def mcq_definition(**overrides: object) -> dict:
    definition = {
        "key": "ALP-01",
        "dimension": "alpha",
        "name": "Alpha choice",
        "description": "Picks the right option.",
        "example": "Which is a colour? A) Red B) Seven",
        "measures": "Accuracy.",
        "caveats": "Tiny sample.",
        "language": "en",
        "status": "ready",
        "item_format": "multiple_choice",
        "solver": "generate",
        "scorer": "mcq_letter",
        "scorer_config": {},
        "system_prompt": "Answer with the letter only.",
        "prompt_template": "Question: {input}\n{choices}\nAnswer:",
        "default_params": {"temperature": 0, "num_predict": 8},
        "quick_items": 2,
        "full_items": 3,
        "sampling": {"stratify_by": [], "group_by": None},
        "estimated_seconds_per_call": 1.5,
        "source": {"name": "Hand-written", "license": "CC0"},
    }
    definition.update(overrides)
    return definition


MCQ_ITEMS = [
    {"id": "a-1", "input": "Pick red.", "choices": ["Red", "Blue"], "target": "A",
     "metadata": {"category": "colour"}},
    {"id": "a-2", "input": "Pick blue.", "choices": ["Red", "Blue"], "target": "B"},
    {"id": "a-3", "input": "Pick green.", "choices": ["Green", "Blue", "Red"], "target": "A"},
]


@pytest.fixture
def catalog_dir(tmp_path: Path) -> Path:
    root = tmp_path / "catalog"
    write_json(
        root / "dimensions.json",
        [
            {"key": "alpha", "name": "Alpha", "description": "First.", "sort_order": 2},
            {"key": "beta", "name": "Beta", "description": "Second.", "sort_order": 1},
        ],
    )
    write_json(root / "alpha" / "alp-01" / "test.json", mcq_definition())
    write_items(root / "alpha" / "alp-01" / "items.jsonl", MCQ_ITEMS)
    write_json(
        root / "beta" / "bet-01" / "test.json",
        mcq_definition(
            key="BET-01",
            dimension="beta",
            name="Beta labels",
            item_format="label",
            scorer="label_first_line",
            scorer_config={"labels": ["positive", "negative"]},
            prompt_template="Text: {input}\nLabels: {labels}",
            quick_items=1,
            full_items=2,
        ),
    )
    write_items(
        root / "beta" / "bet-01" / "items.jsonl",
        [
            {"id": "b-1", "input": "I love it.", "target": "positive"},
            {"id": "b-2", "input": "I hate it.", "target": "negative"},
        ],
    )
    write_json(
        root / "beta" / "bad-01" / "test.json",
        mcq_definition(key="BAD-01", dimension="beta", scorer="llm_judge"),
    )
    write_items(root / "beta" / "bad-01" / "items.jsonl", MCQ_ITEMS)
    return root


@pytest.fixture
def db_session(monkeypatch: pytest.MonkeyPatch, catalog_dir: Path) -> Iterator[Session]:
    monkeypatch.setenv("AUTH_SESSION_SECRET", "test-catalog-secret-0123456789012345678901234")
    monkeypatch.setenv("ADMIN_PANEL_KEY", ADMIN_KEY)
    monkeypatch.setattr(catalog_engine, "CATALOG_DIR", catalog_dir)
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    db = Session(engine)

    def override_get_db() -> Iterator[Session]:
        yield db

    main.app.dependency_overrides[get_db] = override_get_db
    try:
        yield db
    finally:
        main.app.dependency_overrides.pop(get_db, None)
        db.close()
        engine.dispose()


def api_call(
    method: str,
    path: str,
    *,
    payload: dict | None = None,
    cookie: str | None = None,
    admin_key: str | None = None,
) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=main.app)
        headers = {"Cookie": f"aistress_session={cookie}"} if cookie else {}
        if admin_key:
            headers["X-Admin-Key"] = admin_key
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.request(method, path, json=payload, headers=headers)

    return asyncio.run(send())


def create_account(email: str) -> str:
    registration = api_call(
        "POST",
        "/api/auth/register",
        payload={
            "name": email.split("@")[0],
            "email": email,
            "password": "secure-password",
            "password_confirmation": "secure-password",
        },
    )
    assert registration.status_code == 201
    login = api_call(
        "POST", "/api/auth/login", payload={"email": email, "password": "secure-password"}
    )
    assert login.status_code == 200
    parsed_cookie = SimpleCookie()
    parsed_cookie.load(login.headers["set-cookie"])
    return parsed_cookie["aistress_session"].value


def get_test(db: Session, key: str, version: int | None = None):
    statement = select(models.TestCase).where(models.TestCase.key == key)
    if version is None:
        statement = statement.where(models.TestCase.is_current.is_(True))
    else:
        statement = statement.where(models.TestCase.version == version)
    return db.scalar(statement)


def add_execution(db: Session, test) -> None:
    user = models.User(name="runner", email="runner@example.com", password_hash="x")
    model = models.AIModel(
        name="m", version="1", provider="p", category=models.ModelCategory.CONVERSACIONAL
    )
    db.add_all([user, model])
    db.flush()
    evaluation = models.Evaluation(model_id=model.model_id, user_id=user.user_id, batch_id="b-1")
    db.add(evaluation)
    db.flush()
    db.add(
        models.Execution(
            eval_id=evaluation.eval_id,
            test_id=test.test_id,
            item_id=test.items[0].item_id,
            prompt="Pick red.",
        )
    )
    db.commit()


# --------------------------------------------------------------------------- loader


def test_sync_inserts_new_tests_hidden_and_reports_invalid_ones(
    db_session: Session, catalog_dir: Path
) -> None:
    report = catalog_engine.sync_catalog(db_session, catalog_dir)

    assert (report.created, report.updated, report.new_versions, report.unchanged) == (2, 0, 0, 0)
    assert len(report.errors) == 1
    assert report.errors[0]["path"] == "beta/bad-01"
    assert "llm_judge" in report.errors[0]["message"]

    alpha = get_test(db_session, "ALP-01")
    assert alpha.is_active is False
    assert alpha.is_current is True
    assert alpha.version == 1
    assert alpha.item_count == 3
    assert alpha.dimension.key == "alpha"
    assert alpha.definition["scorer"] == "mcq_letter"
    assert [item.external_id for item in alpha.items] == ["a-1", "a-2", "a-3"]
    assert [item.position for item in alpha.items] == [0, 1, 2]
    assert alpha.items[0].meta == {"category": "colour"}
    assert alpha.items[1].meta == {}
    assert get_test(db_session, "BAD-01") is None

    dimensions = db_session.scalars(select(models.Dimension)).all()
    assert {(d.key, d.sort_order, d.is_active) for d in dimensions} == {
        ("alpha", 2, True),
        ("beta", 1, True),
    }


def test_sync_is_idempotent(db_session: Session, catalog_dir: Path) -> None:
    catalog_engine.sync_catalog(db_session, catalog_dir)
    report = catalog_engine.sync_catalog(db_session, catalog_dir)

    assert (report.created, report.updated, report.new_versions, report.unchanged) == (0, 0, 0, 2)
    assert len(db_session.scalars(select(models.TestCase)).all()) == 2
    assert len(db_session.scalars(select(models.Dimension)).all()) == 2


def test_changed_files_update_the_test_in_place_without_executions(
    db_session: Session, catalog_dir: Path
) -> None:
    catalog_engine.sync_catalog(db_session, catalog_dir)
    original = get_test(db_session, "ALP-01")
    original_id = original.test_id
    original.is_active = True
    db_session.commit()

    write_items(
        catalog_dir / "alpha" / "alp-01" / "items.jsonl",
        MCQ_ITEMS + [{"id": "a-4", "input": "Pick blue.", "choices": ["Blue"], "target": "A"}],
    )
    report = catalog_engine.sync_catalog(db_session, catalog_dir)

    assert (report.created, report.updated, report.new_versions, report.unchanged) == (0, 1, 0, 1)
    db_session.expire_all()
    updated = get_test(db_session, "ALP-01")
    assert updated.test_id == original_id
    assert updated.version == 1
    assert updated.is_active is True
    assert updated.item_count == 4
    assert [item.external_id for item in updated.items] == ["a-1", "a-2", "a-3", "a-4"]


def test_admin_edited_display_fields_survive_file_changes(
    db_session: Session, catalog_dir: Path
) -> None:
    catalog_engine.sync_catalog(db_session, catalog_dir)
    test = get_test(db_session, "ALP-01")
    test.name = "Custom admin name"
    db_session.commit()

    write_json(
        catalog_dir / "alpha" / "alp-01" / "test.json",
        mcq_definition(name="Renamed in file", description="New file description."),
    )
    report = catalog_engine.sync_catalog(db_session, catalog_dir)

    assert report.updated == 1
    db_session.expire_all()
    updated = get_test(db_session, "ALP-01")
    assert updated.name == "Custom admin name"
    assert updated.description == "New file description."
    assert updated.definition["name"] == "Renamed in file"


def test_changed_files_create_a_new_version_when_executions_exist(
    db_session: Session, catalog_dir: Path
) -> None:
    catalog_engine.sync_catalog(db_session, catalog_dir)
    test = get_test(db_session, "ALP-01")
    test.is_active = True
    test.name = "Admin title"
    test.param_overrides = {"temperature": 0.5}
    db_session.commit()
    add_execution(db_session, test)

    write_json(
        catalog_dir / "alpha" / "alp-01" / "test.json",
        mcq_definition(description="Second edition."),
    )
    report = catalog_engine.sync_catalog(db_session, catalog_dir)

    assert (report.created, report.updated, report.new_versions) == (0, 0, 1)
    db_session.expire_all()
    old = get_test(db_session, "ALP-01", version=1)
    new = get_test(db_session, "ALP-01")
    assert old.is_current is False
    assert old.is_active is False
    assert len(old.items) == 3
    assert new.version == 2
    assert new.test_id != old.test_id
    assert new.is_current is True
    assert new.is_active is True
    assert new.name == "Admin title"
    assert new.description == "Second edition."
    assert new.param_overrides == {"temperature": 0.5}
    assert new.item_count == 3


def test_loader_rejects_invalid_definitions(db_session: Session, catalog_dir: Path) -> None:
    test_dir = catalog_dir / "alpha" / "alp-01"
    cases = [
        (mcq_definition(full_items=201), MCQ_ITEMS, "full_items"),
        (mcq_definition(quick_items=4, full_items=3), MCQ_ITEMS, "quick_items"),
        (mcq_definition(dimension="gamma"), MCQ_ITEMS, "Unknown dimension"),
        (mcq_definition(solver="debate"), MCQ_ITEMS, "Unknown solver"),
        (mcq_definition(default_params={"top_k": 3}), MCQ_ITEMS, "Unknown parameter"),
        (mcq_definition(name=None), MCQ_ITEMS, "Missing required fields: name"),
        (mcq_definition(), MCQ_ITEMS + [MCQ_ITEMS[0]], "Duplicate item id"),
        (
            mcq_definition(),
            [{"id": "x", "input": "?", "choices": ["A", "B"], "target": "C"}],
            "option letters",
        ),
        (
            mcq_definition(
                scorer="label_first_line", scorer_config={"labels": ["yes", "no"]}
            ),
            [{"id": "x", "input": "?", "target": "maybe"}],
            "configured labels",
        ),
    ]
    for definition, items, expected in cases:
        write_json(test_dir / "test.json", definition)
        write_items(test_dir / "items.jsonl", items)
        report = catalog_engine.sync_catalog(db_session, catalog_dir)
        messages = [error["message"] for error in report.errors if error["path"] == "alpha/alp-01"]
        assert messages and expected in messages[0], (expected, report.errors)
    assert get_test(db_session, "ALP-01") is None


# --------------------------------------------------------------------------- params


def test_validate_params_normalizes_and_rejects_bad_values() -> None:
    assert validate_params({"temperature": 1, "seed": 7, "think": True}) == {
        "temperature": 1.0,
        "seed": 7,
        "think": True,
    }
    assert validate_params(None) == {}
    with pytest.raises(ValueError, match="Unknown parameter: top_k."):
        validate_params({"top_k": 5})
    with pytest.raises(ValueError, match="between 0.0 and 2.0"):
        validate_params({"temperature": 2.5})
    with pytest.raises(ValueError, match="between 512 and 32768"):
        validate_params({"num_ctx": 100})
    with pytest.raises(ValueError, match="whole number"):
        validate_params({"num_predict": 1.5})
    with pytest.raises(ValueError, match="true or false"):
        validate_params({"think": 1})
    with pytest.raises(ValueError, match="number"):
        validate_params({"seed": True})
    with pytest.raises(ValueError, match="between 1 and 5"):
        validate_params({"repetitions": 6})


def test_resolve_params_applies_precedence() -> None:
    assert resolve_params({}, {}) == DEFAULT_PARAMS
    resolved = resolve_params(
        {"temperature": 0, "num_predict": 16},
        {"num_predict": 32, "seed": 1},
        {"seed": 2, "think": True},
    )
    assert resolved == {
        "temperature": 0.0,
        "seed": 2,
        "num_ctx": 4096,
        "num_predict": 32,
        "think": True,
        "repetitions": 1,
    }
    with pytest.raises(ValueError):
        resolve_params({}, {}, {"unknown": 1})


# --------------------------------------------------------------------------- user API


def test_user_catalog_lists_only_active_current_tests(
    db_session: Session, catalog_dir: Path
) -> None:
    catalog_engine.sync_catalog(db_session, catalog_dir)
    cookie = create_account("user@example.com")

    empty = api_call("GET", "/api/tests/catalog", cookie=cookie)
    assert empty.status_code == 200
    # Active dimensions are always listed, in catalog order, even with no visible tests.
    assert [(d["key"], d["test_count"], d["tests"]) for d in empty.json()] == [
        ("beta", 0, []),
        ("alpha", 0, []),
    ]

    alpha = get_test(db_session, "ALP-01")
    beta = get_test(db_session, "BET-01")
    alpha.is_active = True
    db_session.commit()

    catalog = api_call("GET", "/api/tests/catalog", cookie=cookie)
    assert catalog.status_code == 200
    body = catalog.json()
    assert [(d["key"], d["test_count"]) for d in body] == [("beta", 0), ("alpha", 1)]
    summary = body[1]["tests"][0]
    assert summary["key"] == "ALP-01"
    assert summary["item_count"] == 3
    assert summary["quick_items"] == 2
    assert summary["full_items"] == 3
    assert summary["item_format"] == "multiple_choice"
    assert summary["estimated_seconds_per_call"] == 1.5
    # Rescaled for the reference 8B model, like a static preview estimate.
    assert summary["reference_seconds_per_call"] == pytest.approx(1.5 * 0.35)
    assert summary["source"]["name"] == "Hand-written"

    detail = api_call("GET", f"/api/tests/{alpha.test_id}", cookie=cookie)
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["dimension"]["name"] == "Alpha"
    assert detail_body["scorer"] == "mcq_letter"
    assert detail_body["default_params"]["num_predict"] == 8
    assert detail_body["default_params"]["seed"] == 42
    assert [item["external_id"] for item in detail_body["sample_items"]] == ["a-1", "a-2", "a-3"]

    hidden = api_call("GET", f"/api/tests/{beta.test_id}", cookie=cookie)
    assert hidden.status_code == 404
    assert hidden.json()["detail"] == "Test was not found."

    # Hidden dimensions hide their tests from users.
    alpha.dimension.is_active = False
    db_session.commit()
    assert [d["key"] for d in api_call("GET", "/api/tests/catalog", cookie=cookie).json()] == [
        "beta"
    ]
    # ... and from the single-test endpoint.
    in_hidden_dimension = api_call("GET", f"/api/tests/{alpha.test_id}", cookie=cookie)
    assert in_hidden_dimension.status_code == 404
    assert in_hidden_dimension.json()["detail"] == "Test was not found."


def test_catalog_lists_every_active_dimension_with_visible_counts(
    db_session: Session, catalog_dir: Path
) -> None:
    # Regression: a dimension whose tests are all hidden (e.g. its only ready test not yet
    # made visible) used to vanish from the catalog, the filters and the landing page.
    write_json(
        catalog_dir / "dimensions.json",
        [
            {"key": "alpha", "name": "Alpha", "description": "First.", "sort_order": 2},
            {"key": "beta", "name": "Beta", "description": "Second.", "sort_order": 1},
            {"key": "gamma", "name": "Gamma", "description": "Third.", "sort_order": 3},
        ],
    )
    catalog_engine.sync_catalog(db_session, catalog_dir)
    beta = get_test(db_session, "BET-01")
    beta.is_active = True
    db_session.commit()

    body = api_call("GET", "/api/tests/catalog").json()
    assert [
        (d["key"], d["name"], d["description"], d["sort_order"], d["test_count"])
        for d in body
    ] == [
        ("beta", "Beta", "Second.", 1, 1),
        ("alpha", "Alpha", "First.", 2, 0),
        ("gamma", "Gamma", "Third.", 3, 0),
    ]
    assert [t["key"] for t in body[0]["tests"]] == ["BET-01"]
    # Hidden tests are never listed, and the count only covers visible ones.
    assert body[1]["tests"] == []
    assert body[2]["tests"] == []
    assert all(d["test_count"] == len(d["tests"]) for d in body)

    # A dimension hidden by an admin stays hidden, even when it has visible tests.
    beta.dimension.is_active = False
    db_session.commit()
    assert [d["key"] for d in api_call("GET", "/api/tests/catalog").json()] == ["alpha", "gamma"]

    # Sort order follows the dimension catalog, not the test keys.
    gamma = db_session.scalar(select(models.Dimension).where(models.Dimension.key == "gamma"))
    gamma.sort_order = 0
    db_session.commit()
    assert [d["key"] for d in api_call("GET", "/api/tests/catalog").json()] == ["gamma", "alpha"]


def test_superseded_versions_are_not_visible_to_users(
    db_session: Session, catalog_dir: Path
) -> None:
    catalog_engine.sync_catalog(db_session, catalog_dir)
    old = get_test(db_session, "ALP-01")
    old.is_active = True
    db_session.commit()
    old_id = old.test_id
    add_execution(db_session, old)
    write_json(catalog_dir / "alpha" / "alp-01" / "test.json", mcq_definition(caveats="v2"))
    catalog_engine.sync_catalog(db_session, catalog_dir)
    cookie = create_account("user@example.com")

    catalog = api_call("GET", "/api/tests/catalog", cookie=cookie).json()
    alpha_entry = next(d for d in catalog if d["key"] == "alpha")
    assert [(t["key"], t["version"]) for t in alpha_entry["tests"]] == [("ALP-01", 2)]
    assert alpha_entry["test_count"] == 1
    assert api_call("GET", f"/api/tests/{old_id}", cookie=cookie).status_code == 404


def test_guests_can_browse_the_visible_catalog(db_session: Session, catalog_dir: Path) -> None:
    catalog_engine.sync_catalog(db_session, catalog_dir)
    cookie = create_account("user@example.com")

    guest_empty = api_call("GET", "/api/tests/catalog")
    assert guest_empty.status_code == 200
    assert all(d["tests"] == [] and d["test_count"] == 0 for d in guest_empty.json())

    alpha = get_test(db_session, "ALP-01")
    beta = get_test(db_session, "BET-01")
    alpha.is_active = True
    alpha.param_overrides = {"num_predict": 12}
    db_session.commit()

    # Guests get exactly what signed-in users get: visible tests only, no admin fields.
    guest_catalog = api_call("GET", "/api/tests/catalog")
    user_catalog = api_call("GET", "/api/tests/catalog", cookie=cookie)
    assert guest_catalog.status_code == 200
    assert guest_catalog.json() == user_catalog.json()
    assert [(d["key"], d["test_count"]) for d in guest_catalog.json()] == [
        ("beta", 0),
        ("alpha", 1),
    ]
    summary = guest_catalog.json()[1]["tests"][0]
    for admin_field in ("is_current", "param_overrides", "has_executions", "updated_at"):
        assert admin_field not in summary

    guest_detail = api_call("GET", f"/api/tests/{alpha.test_id}")
    user_detail = api_call("GET", f"/api/tests/{alpha.test_id}", cookie=cookie)
    assert guest_detail.status_code == 200
    assert guest_detail.json() == user_detail.json()
    detail_body = guest_detail.json()
    assert "param_overrides" not in detail_body
    assert detail_body["default_params"]["num_predict"] == 12
    # Only the limited sample is exposed, never the full item set or item metadata.
    assert len(detail_body["sample_items"]) == SAMPLE_ITEM_COUNT
    assert all("metadata" not in item for item in detail_body["sample_items"])

    # Hidden tests, hidden dimensions and unknown ids are 404 for guests too.
    hidden = api_call("GET", f"/api/tests/{beta.test_id}")
    assert hidden.status_code == 404
    assert hidden.json()["detail"] == "Test was not found."
    assert api_call("GET", "/api/tests/999999").status_code == 404
    alpha.dimension.is_active = False
    db_session.commit()
    assert [d["key"] for d in api_call("GET", "/api/tests/catalog").json()] == ["beta"]
    assert api_call("GET", f"/api/tests/{alpha.test_id}").status_code == 404

    # Admin endpoints stay protected.
    assert api_call("GET", "/api/admin/tests").status_code == 401
    assert api_call("GET", f"/api/admin/tests/{alpha.test_id}/items").status_code == 401


def test_guest_sample_items_are_limited(db_session: Session, catalog_dir: Path) -> None:
    many_items = [
        {"id": f"m-{index}", "input": f"Pick {index}.", "choices": ["Yes", "No"], "target": "A"}
        for index in range(1, 8)
    ]
    write_items(catalog_dir / "alpha" / "alp-01" / "items.jsonl", many_items)
    catalog_engine.sync_catalog(db_session, catalog_dir)
    alpha = get_test(db_session, "ALP-01")
    alpha.is_active = True
    db_session.commit()

    body = api_call("GET", f"/api/tests/{alpha.test_id}").json()
    assert body["item_count"] == 7
    assert [item["external_id"] for item in body["sample_items"]] == ["m-1", "m-2", "m-3"]


# --------------------------------------------------------------------------- admin API


def test_admin_test_list_requires_admin(db_session: Session, catalog_dir: Path) -> None:
    catalog_engine.sync_catalog(db_session, catalog_dir)
    cookie = create_account("user@example.com")

    assert api_call("GET", "/api/admin/tests", cookie=cookie).status_code == 403
    assert api_call("GET", "/api/admin/tests").status_code == 401
    assert api_call("POST", "/api/admin/tests/sync", cookie=cookie).status_code == 403

    response = api_call("GET", "/api/admin/tests", admin_key=ADMIN_KEY)
    assert response.status_code == 200
    body = response.json()
    assert [dimension["key"] for dimension in body] == ["beta", "alpha"]
    alpha_test = body[1]["tests"][0]
    assert alpha_test["key"] == "ALP-01"
    assert alpha_test["is_active"] is False
    assert alpha_test["is_current"] is True
    assert alpha_test["param_overrides"] == {}
    assert alpha_test["default_params"]["num_predict"] == 8
    assert alpha_test["has_executions"] is False
    assert alpha_test["updated_at"] is not None


def test_admin_can_patch_tests_with_validation(db_session: Session, catalog_dir: Path) -> None:
    catalog_engine.sync_catalog(db_session, catalog_dir)
    test_id = get_test(db_session, "ALP-01").test_id
    path = f"/api/admin/tests/{test_id}"

    for payload in (
        {"name": "   "},
        {"name": "x" * 201},
        {"name": None},
        {"is_active": None},
        {"param_overrides": {"top_k": 1}},
        {"param_overrides": {"temperature": 3}},
        {"param_overrides": {"repetitions": 0}},
        {"param_overrides": {"repetitions": 6}},
        {"param_overrides": {"repetitions": 2.5}},
        {"param_overrides": {"repetitions": True}},
        {"unexpected": 1},
    ):
        assert api_call("PATCH", path, payload=payload, admin_key=ADMIN_KEY).status_code == 422

    updated = api_call(
        "PATCH",
        path,
        payload={
            "name": "  Friendly name ",
            "description": "Shown to users.",
            "is_active": True,
            "param_overrides": {"temperature": 0.7, "repetitions": 2},
        },
        admin_key=ADMIN_KEY,
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["name"] == "Friendly name"
    assert body["description"] == "Shown to users."
    assert body["is_active"] is True
    assert body["param_overrides"] == {"temperature": 0.7, "repetitions": 2}
    assert body["default_params"]["temperature"] == 0.7
    assert body["default_params"]["num_predict"] == 8
    assert body["default_params"]["repetitions"] == 2
    # Leaving a field out of the overrides goes back to the test's default.
    cleared = api_call(
        "PATCH", path, payload={"param_overrides": {"temperature": 0.7}}, admin_key=ADMIN_KEY
    ).json()
    assert cleared["param_overrides"] == {"temperature": 0.7}
    assert cleared["default_params"]["repetitions"] == 1
    assert api_call("PATCH", "/api/admin/tests/9999", payload={}, admin_key=ADMIN_KEY).status_code == 404

    cookie = create_account("user@example.com")
    assert api_call("PATCH", path, payload={"is_active": False}, cookie=cookie).status_code == 403


def test_admin_can_patch_dimensions(db_session: Session, catalog_dir: Path) -> None:
    catalog_engine.sync_catalog(db_session, catalog_dir)
    dimension = db_session.scalar(select(models.Dimension).where(models.Dimension.key == "alpha"))
    path = f"/api/admin/dimensions/{dimension.dimension_id}"

    assert api_call("PATCH", path, payload={"name": ""}, admin_key=ADMIN_KEY).status_code == 422
    response = api_call(
        "PATCH",
        path,
        payload={"name": "Alpha renamed", "is_active": False},
        admin_key=ADMIN_KEY,
    )
    assert response.status_code == 200
    assert response.json() == {
        "dimension_id": dimension.dimension_id,
        "key": "alpha",
        "name": "Alpha renamed",
        "description": "First.",
        "is_active": False,
        "sort_order": 2,
    }
    # A later sync keeps the admin's dimension name.
    catalog_engine.sync_catalog(db_session, catalog_dir)
    db_session.expire_all()
    assert db_session.get(models.Dimension, dimension.dimension_id).name == "Alpha renamed"


def test_admin_items_are_paginated(db_session: Session, catalog_dir: Path) -> None:
    catalog_engine.sync_catalog(db_session, catalog_dir)
    test_id = get_test(db_session, "ALP-01").test_id
    path = f"/api/admin/tests/{test_id}/items"

    page = api_call("GET", f"{path}?offset=1&limit=1", admin_key=ADMIN_KEY)
    assert page.status_code == 200
    assert page.json()["total"] == 3
    assert page.json()["items"] == [
        {
            "item_id": page.json()["items"][0]["item_id"],
            "external_id": "a-2",
            "position": 1,
            "input": "Pick blue.",
            "choices": ["Red", "Blue"],
            "target": "B",
            "turns": None,
            "metadata": {},
        }
    ]
    assert api_call("GET", f"{path}?limit=201", admin_key=ADMIN_KEY).status_code == 422
    assert api_call("GET", "/api/admin/tests/9999/items", admin_key=ADMIN_KEY).status_code == 404


def test_admin_sync_endpoint_returns_report(db_session: Session) -> None:
    first = api_call("POST", "/api/admin/tests/sync", admin_key=ADMIN_KEY)
    assert first.status_code == 200
    assert first.json()["created"] == 2
    assert first.json()["errors"][0]["path"] == "beta/bad-01"

    second = api_call("POST", "/api/admin/tests/sync", admin_key=ADMIN_KEY)
    assert second.json()["unchanged"] == 2
    assert second.json()["created"] == 0
