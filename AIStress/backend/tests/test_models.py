import asyncio
from collections.abc import Iterator
from datetime import datetime
from http.cookies import SimpleCookie

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import main, models
from app.database import Base, get_db


@pytest.fixture
def db_session(monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    monkeypatch.setenv("AUTH_SESSION_SECRET", "test-models-secret-012345678901234567890123")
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
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            return await client.request(
                method,
                path,
                json=payload,
                headers=headers,
            )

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
        "POST",
        "/api/auth/login",
        payload={"email": email, "password": "secure-password"},
    )
    assert login.status_code == 200
    parsed_cookie = SimpleCookie()
    parsed_cookie.load(login.headers["set-cookie"])
    return parsed_cookie["aistress_session"].value


def add_admin(db: Session) -> str:
    cookie = create_account("admin@example.com")
    admin = db.scalar(select(models.User).where(models.User.email == "admin@example.com"))
    assert admin is not None
    admin.role = models.UserRole.ADMIN
    db.commit()
    return cookie


def test_public_catalog_filters_only_active_models(db_session: Session) -> None:
    active = models.AIModel(
        name="Hosted Qwen",
        version="latest",
        provider="qwen",
        runtime="OPENAI",
        description="A conversational model",
        family="qwen",
        parameter_size="7B",
        model_format="gguf",
        capabilities=["completion", "tools"],
        category=models.ModelCategory.CONVERSACIONAL,
    )
    inactive = models.AIModel(
        name="Inactive Qwen",
        version="1",
        provider="qwen",
        runtime="OPENAI",
        family="qwen",
        parameter_size="3B",
        model_format="gguf",
        capabilities=["completion"],
        category=models.ModelCategory.CONVERSACIONAL,
        is_active=False,
    )
    db_session.add_all([active, inactive])
    db_session.commit()

    public_list = api_call("GET", "/api/models")
    filtered = api_call(
        "GET",
        "/api/models?provider=qwen&parameter_size=7B&capability=tools",
    )
    hidden_detail = api_call("GET", f"/api/models/{inactive.model_id}")

    assert public_list.status_code == 200
    assert [item["name"] for item in public_list.json()] == ["Hosted Qwen"]
    assert filtered.status_code == 200
    assert [item["model_id"] for item in filtered.json()] == [active.model_id]
    assert hidden_detail.status_code == 404


def test_catalog_sort_options_use_name_as_secondary_order(db_session: Session) -> None:
    cookie = create_account("sorter@example.com")
    owner = db_session.scalar(
        select(models.User).where(models.User.email == "sorter@example.com")
    )
    assert owner is not None

    def external(name: str, provider: str, category: models.ModelCategory) -> models.AIModel:
        return models.AIModel(
            name=name,
            version="1",
            provider=provider,
            runtime="OPENAI",
            category=category,
        )

    def local(name: str, category: models.ModelCategory) -> models.AIModel:
        return models.AIModel(
            name=name,
            version="latest",
            provider="ollama",
            runtime="OLLAMA",
            runtime_model_name=name,
            ollama_base_url="http://127.0.0.1:11434",
            ollama_user_id=owner.user_id,
            category=category,
        )

    db_session.add_all(
        [
            external("Delta", "beta", models.ModelCategory.VIDEO),
            external("Alpha", "zeta", models.ModelCategory.ESPECIALIZADO_EN_RAZONAMIENTO),
            external("Charlie", "beta", models.ModelCategory.AUDIO),
            local("Echo", models.ModelCategory.CONVERSACIONAL),
            local("Bravo", models.ModelCategory.AUDIO),
        ]
    )
    db_session.commit()

    def names(sort: str) -> list[str]:
        response = api_call("GET", f"/api/models?sort={sort}", cookie=cookie)
        assert response.status_code == 200
        return [item["name"] for item in response.json()]

    assert names("name") == ["Alpha", "Bravo", "Charlie", "Delta", "Echo"]
    assert names("provider") == ["Charlie", "Delta", "Bravo", "Echo", "Alpha"]
    # Local (Ollama) models first, then external, each group by name.
    assert names("runtime") == ["Bravo", "Echo", "Alpha", "Charlie", "Delta"]
    # Categories follow their English labels: Audio, Conversational, Reasoning, Video.
    assert names("category") == ["Bravo", "Charlie", "Echo", "Alpha", "Delta"]

    invalid = api_call("GET", "/api/models?sort=popularity", cookie=cookie)
    assert invalid.status_code == 422


def test_user_can_discover_and_register_private_ollama_model(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_cookie = create_account("ollama-owner@example.com")
    owner = db_session.scalar(
        select(models.User).where(models.User.email == "ollama-owner@example.com")
    )
    assert owner is not None
    server_url = "http://192.168.10.5:11434"
    monkeypatch.setattr(
        main,
        "ollama_models",
        lambda *, base_url: [
            {
                "name": "llama3.2:1b",
                "size": 1_000,
                "modified_at": "2026-01-01T00:00:00Z",
                "digest": "0123456789abcdef",
                "details": {
                    "family": "llama",
                    "parameter_size": "1B",
                    "format": "gguf",
                    "quantization_level": "Q4_K_M",
                },
            }
        ] if base_url == server_url else [],
    )
    monkeypatch.setattr(
        main,
        "ollama_model_details",
        lambda _, *, base_url: {
            "details": {
                "family": "llama",
                "parameter_size": "1B",
                "format": "gguf",
                "quantization_level": "Q4_K_M",
            },
            "capabilities": ["text", "tools"],
        } if base_url == server_url else {},
    )

    discovery = api_call(
        "POST",
        "/api/profile/ollama/discover",
        payload={"base_url": server_url},
        cookie=user_cookie,
    )
    registered = api_call(
        "POST",
        "/api/profile/ollama/models",
        payload={
            "name": "llama3.2:1b",
            "description": "Small local conversational model.",
            "base_url": server_url,
        },
        cookie=user_cookie,
    )

    assert discovery.status_code == 200
    assert discovery.json()[0]["family"] == "llama"
    assert registered.status_code == 201
    result = registered.json()
    assert result["runtime"] == "OLLAMA"
    assert result["provider"] == "llama"
    assert result["parameter_size"] == "1B"
    assert result["model_format"] == "gguf"
    assert result["quantization"] == "Q4_K_M"
    assert result["capabilities"] == ["text", "tools"]
    assert result["category"] == "CONVERSACIONAL"
    registered_model = db_session.get(models.AIModel, result["model_id"])
    assert registered_model is not None
    assert registered_model.ollama_user_id == owner.user_id
    assert registered_model.ollama_base_url == server_url

    owned_models = api_call(
        "GET",
        "/api/profile/ollama/models",
        cookie=user_cookie,
    )
    public_list = api_call("GET", "/api/models", cookie=user_cookie)
    anonymous_list = api_call("GET", "/api/models")
    assert [item["model_id"] for item in owned_models.json()] == [result["model_id"]]
    assert [item["model_id"] for item in public_list.json()] == [result["model_id"]]
    assert anonymous_list.json() == []

    duplicate = api_call(
        "POST",
        "/api/profile/ollama/models",
        payload={
            "name": "llama3.2:1b",
            "description": "Duplicate",
            "base_url": server_url,
        },
        cookie=user_cookie,
    )
    assert duplicate.status_code == 409

    another_user = create_account("other-ollama@example.com")
    assert api_call("GET", "/api/models", cookie=another_user).json() == []
    assert api_call(
        "GET",
        f"/api/models/{result['model_id']}",
        cookie=another_user,
    ).status_code == 404

    deactivated = api_call(
        "PATCH",
        f"/api/profile/ollama/models/{result['model_id']}",
        payload={"is_active": False},
        cookie=user_cookie,
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    assert api_call("GET", "/api/models", cookie=user_cookie).json() == []

    reactivated = api_call(
        "PATCH",
        f"/api/profile/ollama/models/{result['model_id']}",
        payload={"is_active": True},
        cookie=user_cookie,
    )
    assert reactivated.status_code == 200

    updated = api_call(
        "PATCH",
        f"/api/profile/ollama/models/{result['model_id']}",
        payload={
            "name": "Llama display name",
            "version": "2026.1",
            "provider": "Meta",
            "category": "IMAGE",
            "country": "United States",
            "year": 2025,
            "parameter_size": "1B",
            "description": "Updated local model metadata.",
            "capabilities": ["text", "image"],
        },
        cookie=user_cookie,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Llama display name"
    assert updated.json()["version"] == "2026.1"
    assert updated.json()["provider"] == "Meta"
    assert updated.json()["category"] == "IMAGE"
    assert updated.json()["country"] == "United States"
    assert updated.json()["year"] == 2025
    assert updated.json()["parameter_size"] == "1B"
    assert updated.json()["description"] == "Updated local model metadata."
    assert updated.json()["capabilities"] == ["text", "image"]


def test_model_management_requires_admin_and_external_category_is_manual(
    db_session: Session,
) -> None:
    user_cookie = create_account("user@example.com")
    denied = api_call("GET", "/api/admin/models", cookie=user_cookie)
    denied_create = api_call(
        "POST",
        "/api/admin/models",
        payload={
            "name": "External",
            "version": "1",
            "provider": "OpenAI",
            "runtime": "OPENAI",
            "category": "CONVERSACIONAL",
            "description": "Hosted model",
            "country": "United States",
            "year": 2024,
        },
        cookie=user_cookie,
    )
    assert denied.status_code == 403
    assert denied_create.status_code == 403

    admin_cookie = add_admin(db_session)
    created = api_call(
        "POST",
        "/api/admin/models",
        payload={
            "name": "Hosted model",
            "version": "1",
            "provider": "OpenAI",
            "runtime": "OPENAI",
            "category": "CONVERSACIONAL",
            "description": "Hosted conversational model",
            "capabilities": ["text", "tools"],
            "country": "United States",
            "year": 2024,
        },
        cookie=admin_cookie,
    )
    assert created.status_code == 201
    updated = api_call(
        "PATCH",
        f"/api/admin/models/{created.json()['model_id']}",
        payload={"description": "Updated description"},
        cookie=admin_cookie,
    )
    assert updated.status_code == 200
    assert updated.json()["description"] == "Updated description"
    deactivated = api_call(
        "DELETE",
        f"/api/admin/models/{created.json()['model_id']}",
        cookie=admin_cookie,
    )
    assert deactivated.status_code == 204
    assert db_session.get(models.AIModel, created.json()["model_id"]).is_active is False


def test_admin_panel_key_authorizes_admin_routes_without_a_user_account(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ADMIN_PANEL_KEY", "a-test-admin-panel-key")
    users = api_call(
        "GET",
        "/api/users",
        admin_key="a-test-admin-panel-key",
    )
    catalog = api_call(
        "GET",
        "/api/admin/models",
        admin_key="a-test-admin-panel-key",
    )
    invalid_key = api_call(
        "GET",
        "/api/admin/models",
        admin_key="incorrect-key",
    )
    assert users.status_code == 200
    assert catalog.status_code == 200
    assert invalid_key.status_code == 401


def test_admin_model_catalog_excludes_user_managed_ollama_models(
    db_session: Session,
) -> None:
    admin_cookie = add_admin(db_session)
    owner = models.User(
        name="Owner",
        email="owner@example.com",
        password_hash=main.hash_password("secure-password"),
        role=models.UserRole.USER,
    )
    db_session.add(owner)
    db_session.flush()
    ollama_model = models.AIModel(
        name="Private model",
        version="latest",
        provider="local",
        runtime="OLLAMA",
        runtime_model_name="local:latest",
        ollama_base_url="http://127.0.0.1:11434",
        ollama_user_id=owner.user_id,
        category=models.ModelCategory.CONVERSACIONAL,
    )
    external = models.AIModel(
        name="External model",
        version="1",
        provider="external",
        runtime="OPENAI",
        category=models.ModelCategory.CONVERSACIONAL,
    )
    db_session.add_all([ollama_model, external])
    db_session.commit()
    catalog = api_call("GET", "/api/admin/models", cookie=admin_cookie)
    assert catalog.status_code == 200
    assert [item["model_id"] for item in catalog.json()] == [external.model_id]


def test_ollama_status_requires_login_and_reports_server_failures(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cookie = create_account("viewer@example.com")
    viewer = db_session.scalar(
        select(models.User).where(models.User.email == "viewer@example.com")
    )
    assert viewer is not None
    db_session.add(
        models.AIModel(
            name="Installed model",
            version="latest",
            provider="llama",
            runtime="OLLAMA",
            runtime_model_name="llama:latest",
            ollama_base_url="http://127.0.0.1:11434",
            ollama_user_id=viewer.user_id,
            category=models.ModelCategory.CONVERSACIONAL,
        )
    )
    db_session.commit()
    monkeypatch.setattr(
        main,
        "ollama_models",
        lambda *, base_url: [{"name": "llama:latest"}],
    )
    available = api_call(
        "GET",
        "/api/models/status/ollama",
        cookie=cookie,
    )
    assert available.status_code == 200
    assert available.json()["server_available"] is True
    assert available.json()["models"][0]["available"] is True

    monkeypatch.setattr(
        main,
        "ollama_models",
        lambda *, base_url: (_ for _ in ()).throw(main.OllamaUnavailableError("offline")),
    )
    offline = api_call(
        "GET",
        "/api/models/status/ollama",
        cookie=cookie,
    )
    anonymous = api_call("GET", "/api/models/status/ollama")
    assert offline.status_code == 200
    assert offline.json()["server_available"] is False
    assert offline.json()["models"][0]["available"] is False
    assert anonymous.status_code == 401


def test_ollama_connection_test_runs_generation_only_for_visible_models(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cookie = create_account("connection-owner@example.com")
    owner = db_session.scalar(
        select(models.User).where(models.User.email == "connection-owner@example.com")
    )
    assert owner is not None
    local_model = models.AIModel(
        name="Local test model",
        version="latest",
        provider="llama",
        runtime="OLLAMA",
        runtime_model_name="llama3.2:1b",
        ollama_base_url="http://127.0.0.1:11434",
        ollama_user_id=owner.user_id,
        category=models.ModelCategory.CONVERSACIONAL,
    )
    db_session.add(local_model)
    db_session.commit()
    captured_request = {}

    def generate(name, prompt, *, base_url, num_predict):
        captured_request.update(
            name=name,
            prompt=prompt,
            base_url=base_url,
            num_predict=num_predict,
        )
        return {"response": "OK", "done": True}

    monkeypatch.setattr(main, "ollama_generate", generate)
    response = api_call(
        "POST",
        f"/api/models/{local_model.model_id}/test-connection",
        cookie=cookie,
    )

    assert response.status_code == 200
    assert response.json()["connected"] is True
    assert response.json()["response"] == "OK"
    assert response.json()["duration_ms"] >= 0
    assert captured_request == {
        "name": "llama3.2:1b",
        "prompt": "Reply with one short sentence confirming that you can answer messages.",
        "base_url": "http://127.0.0.1:11434",
        "num_predict": 32,
    }

    other_cookie = create_account("connection-other@example.com")
    hidden = api_call(
        "POST",
        f"/api/models/{local_model.model_id}/test-connection",
        cookie=other_cookie,
    )
    anonymous = api_call(
        "POST",
        f"/api/models/{local_model.model_id}/test-connection",
    )
    assert hidden.status_code == 404
    assert anonymous.status_code == 401

    monkeypatch.setattr(
        main,
        "ollama_generate",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            main.OllamaUnavailableError("offline")
        ),
    )
    unavailable = api_call(
        "POST",
        f"/api/models/{local_model.model_id}/test-connection",
        cookie=cookie,
    )
    assert unavailable.status_code == 503

    monkeypatch.setattr(main, "ollama_generate", lambda *args, **kwargs: {"response": ""})
    empty_response = api_call(
        "POST",
        f"/api/models/{local_model.model_id}/test-connection",
        cookie=cookie,
    )
    assert empty_response.status_code == 502
    assert "no visible text" in empty_response.json()["detail"]


def test_ollama_models_are_visible_but_do_not_accept_api_configurations(
    db_session: Session,
) -> None:
    cookie = create_account("ollama-user@example.com")
    owner = db_session.scalar(
        select(models.User).where(models.User.email == "ollama-user@example.com")
    )
    assert owner is not None
    model = models.AIModel(
        name="qwen3:latest",
        version="latest",
        provider="qwen3",
        runtime="OLLAMA",
        runtime_model_name="qwen3:latest",
        ollama_base_url="http://127.0.0.1:11434",
        ollama_user_id=owner.user_id,
        category=models.ModelCategory.CONVERSACIONAL,
    )
    db_session.add(model)
    db_session.commit()

    visible = api_call(
        "GET",
        "/api/profile/api-configurations",
        cookie=cookie,
    )
    rejected = api_call(
        "POST",
        f"/api/profile/api-configurations/{model.model_id}",
        payload={},
        cookie=cookie,
    )
    assert visible.status_code == 200
    assert [item["model_id"] for item in visible.json()["models"]] == [model.model_id]
    assert visible.json()["configurations"] == []
    assert rejected.status_code == 409
    assert rejected.json()["detail"] == "Ollama models do not require API configurations."
    saved = db_session.scalar(
        select(models.Configuration).where(
            models.Configuration.user_id.is_not(None),
            models.Configuration.model_id == model.model_id,
        )
    )
    assert saved is None


def external_model_payload(**overrides) -> dict:
    payload = {
        "name": "Hosted model",
        "version": "1",
        "provider": "OpenAI",
        "runtime": "OPENAI",
        "category": "CONVERSACIONAL",
        "description": "Hosted conversational model",
        "country": "United States",
        "year": 2024,
    }
    payload.update(overrides)
    return payload


def test_external_model_parameter_size_is_optional_and_normalized(
    db_session: Session,
) -> None:
    admin_cookie = add_admin(db_session)
    with_size = api_call(
        "POST",
        "/api/admin/models",
        payload=external_model_payload(name="Sized model", parameter_size="  70B "),
        cookie=admin_cookie,
    )
    without_size = api_call(
        "POST",
        "/api/admin/models",
        payload=external_model_payload(name="Undisclosed model"),
        cookie=admin_cookie,
    )
    blank_size = api_call(
        "POST",
        "/api/admin/models",
        payload=external_model_payload(name="Blank model", parameter_size="   "),
        cookie=admin_cookie,
    )
    too_long = api_call(
        "POST",
        "/api/admin/models",
        payload=external_model_payload(name="Too long", parameter_size="9" * 81),
        cookie=admin_cookie,
    )

    assert with_size.status_code == 201
    assert with_size.json()["parameter_size"] == "70B"
    assert (
        db_session.get(models.AIModel, with_size.json()["model_id"]).parameter_size
        == "70B"
    )
    assert without_size.status_code == 201
    assert without_size.json()["parameter_size"] is None
    assert blank_size.status_code == 201
    assert blank_size.json()["parameter_size"] is None
    assert too_long.status_code == 422

    updated = api_call(
        "PATCH",
        f"/api/admin/models/{without_size.json()['model_id']}",
        payload={"parameter_size": " 8x7B "},
        cookie=admin_cookie,
    )
    assert updated.status_code == 200
    assert updated.json()["parameter_size"] == "8x7B"
    cleared = api_call(
        "PATCH",
        f"/api/admin/models/{with_size.json()['model_id']}",
        payload={"parameter_size": ""},
        cookie=admin_cookie,
    )
    assert cleared.status_code == 200
    assert cleared.json()["parameter_size"] is None


def test_external_model_country_and_year_are_persisted_and_listed(
    db_session: Session,
) -> None:
    admin_cookie = add_admin(db_session)
    created = api_call(
        "POST",
        "/api/admin/models",
        payload=external_model_payload(
            name="Located model", country="  France ", year=2023
        ),
        cookie=admin_cookie,
    )

    assert created.status_code == 201
    assert created.json()["country"] == "France"
    assert created.json()["year"] == 2023
    saved = db_session.get(models.AIModel, created.json()["model_id"])
    assert saved.country == "France"
    assert saved.year == 2023

    catalog = api_call("GET", "/api/models")
    assert catalog.status_code == 200
    listed = next(
        item
        for item in catalog.json()
        if item["model_id"] == created.json()["model_id"]
    )
    assert listed["country"] == "France"
    assert listed["year"] == 2023

    detail = api_call("GET", f"/api/models/{created.json()['model_id']}")
    assert detail.status_code == 200
    assert detail.json()["country"] == "France"
    assert detail.json()["year"] == 2023

    admin_catalog = api_call("GET", "/api/admin/models", cookie=admin_cookie)
    assert admin_catalog.status_code == 200
    assert admin_catalog.json()[0]["country"] == "France"
    assert admin_catalog.json()[0]["year"] == 2023


def test_external_model_country_and_year_are_required_and_validated(
    db_session: Session,
) -> None:
    admin_cookie = add_admin(db_session)
    without_country = external_model_payload(name="No country")
    without_country.pop("country")
    without_year = external_model_payload(name="No year")
    without_year.pop("year")
    next_year = datetime.now().year + 1

    invalid_payloads = [
        without_country,
        without_year,
        external_model_payload(name="Blank country", country="   "),
        external_model_payload(name="Empty country", country=""),
        external_model_payload(name="Long country", country="x" * 121),
        external_model_payload(name="Old model", year=1949),
        external_model_payload(name="Future model", year=next_year + 1),
        external_model_payload(name="Null country", country=None),
        external_model_payload(name="Null year", year=None),
    ]
    for payload in invalid_payloads:
        response = api_call(
            "POST", "/api/admin/models", payload=payload, cookie=admin_cookie
        )
        assert response.status_code == 422, payload["name"]

    lower_bound = api_call(
        "POST",
        "/api/admin/models",
        payload=external_model_payload(name="Oldest model", year=1950),
        cookie=admin_cookie,
    )
    upper_bound = api_call(
        "POST",
        "/api/admin/models",
        payload=external_model_payload(
            name="Next year model", year=next_year, country="x" * 120
        ),
        cookie=admin_cookie,
    )
    assert lower_bound.status_code == 201
    assert upper_bound.status_code == 201
    assert len(db_session.scalars(select(models.AIModel)).all()) == 2


def test_admin_can_update_external_model_country_and_year(
    db_session: Session,
) -> None:
    admin_cookie = add_admin(db_session)
    created = api_call(
        "POST",
        "/api/admin/models",
        payload=external_model_payload(),
        cookie=admin_cookie,
    )
    assert created.status_code == 201
    model_id = created.json()["model_id"]

    updated = api_call(
        "PATCH",
        f"/api/admin/models/{model_id}",
        payload={"country": " China ", "year": 2025},
        cookie=admin_cookie,
    )
    assert updated.status_code == 200
    assert updated.json()["country"] == "China"
    assert updated.json()["year"] == 2025
    saved = db_session.get(models.AIModel, model_id)
    db_session.refresh(saved)
    assert saved.country == "China"
    assert saved.year == 2025

    untouched = api_call(
        "PATCH",
        f"/api/admin/models/{model_id}",
        payload={"description": "Only description"},
        cookie=admin_cookie,
    )
    assert untouched.status_code == 200
    assert untouched.json()["country"] == "China"
    assert untouched.json()["year"] == 2025

    for payload in (
        {"country": "   "},
        {"country": "x" * 121},
        {"year": 1949},
        {"year": datetime.now().year + 2},
    ):
        rejected = api_call(
            "PATCH",
            f"/api/admin/models/{model_id}",
            payload=payload,
            cookie=admin_cookie,
        )
        assert rejected.status_code == 422, payload

    catalog = api_call("GET", "/api/models")
    assert catalog.json()[0]["country"] == "China"
    assert catalog.json()[0]["year"] == 2025


def test_external_status_reports_user_and_organization_configurations(
    db_session: Session,
) -> None:
    solo_cookie = create_account("solo@example.com")
    member_cookie = create_account("member@example.com")
    unconfigured_cookie = create_account("nobody@example.com")
    solo = db_session.scalar(
        select(models.User).where(models.User.email == "solo@example.com")
    )
    member = db_session.scalar(
        select(models.User).where(models.User.email == "member@example.com")
    )
    assert solo is not None and member is not None

    organization = models.Organization(
        name="Shared org",
        description="Organization with shared configurations",
        address="Main street 1",
    )
    db_session.add(organization)
    db_session.flush()
    member.org_id = organization.org_id

    user_configured = models.AIModel(
        name="User configured",
        version="1",
        provider="openai",
        runtime="OPENAI",
        category=models.ModelCategory.CONVERSACIONAL,
    )
    org_configured = models.AIModel(
        name="Org configured",
        version="1",
        provider="anthropic",
        runtime="ANTHROPIC",
        category=models.ModelCategory.CONVERSACIONAL,
    )
    inactive = models.AIModel(
        name="Inactive external",
        version="1",
        provider="other",
        runtime="OTHER",
        category=models.ModelCategory.CONVERSACIONAL,
        is_active=False,
    )
    ollama_model = models.AIModel(
        name="Local model",
        version="latest",
        provider="local",
        runtime="OLLAMA",
        runtime_model_name="local:latest",
        ollama_base_url="http://127.0.0.1:11434",
        ollama_user_id=solo.user_id,
        category=models.ModelCategory.CONVERSACIONAL,
    )
    db_session.add_all([user_configured, org_configured, inactive, ollama_model])
    db_session.flush()
    db_session.add_all(
        [
            models.Configuration(
                user_id=solo.user_id, model_id=user_configured.model_id
            ),
            models.Configuration(
                organization_id=organization.org_id,
                model_id=org_configured.model_id,
            ),
        ]
    )
    db_session.commit()

    def statuses(cookie: str) -> dict[int, bool]:
        response = api_call("GET", "/api/models/status/external", cookie=cookie)
        assert response.status_code == 200
        assert set(response.json()) == {"models"}
        return {
            item["model_id"]: item["configured"] for item in response.json()["models"]
        }

    assert statuses(solo_cookie) == {
        user_configured.model_id: True,
        org_configured.model_id: False,
    }
    assert statuses(member_cookie) == {
        user_configured.model_id: False,
        org_configured.model_id: True,
    }
    assert statuses(unconfigured_cookie) == {
        user_configured.model_id: False,
        org_configured.model_id: False,
    }
    assert api_call("GET", "/api/models/status/external").status_code == 401
