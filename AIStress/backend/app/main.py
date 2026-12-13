import hmac
import logging
import os
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from uuid import uuid4

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import case, delete, func, or_, select, text, update
from sqlalchemy.exc import (
    DBAPIError,
    IntegrityError,
    InterfaceError,
    OperationalError,
    SQLAlchemyError,
)
from sqlalchemy.orm import Session, selectinload
from starlette.responses import JSONResponse

from app import models
from app.auth import (
    SESSION_COOKIE_NAME,
    SESSION_MAX_AGE_SECONDS,
    create_session_token,
    get_session_user_id,
)
from app.database import Base, engine, get_db, install_database_constraints
from app.credentials import encrypt_credentials
from app.ollama import (
    OllamaUnavailableError,
    ollama_generate,
    ollama_model_details,
    ollama_models,
    validate_ollama_base_url,
)
from app.passwords import hash_password, verify_password
from app.schemas import (
    APIConfigurationCollectionOut,
    APIConfigurationCreate,
    APIConfigurationOut,
    APIConfigurationUpdate,
    APIModelOut,
    AccountDeactivationRequest,
    AccountUpdate,
    CurrentPasswordRequest,
    ExternalModelCreate,
    ExternalModelStatusCollectionOut,
    ExternalModelStatusOut,
    LoginRequest,
    ModelCatalogOut,
    ModelUpdate,
    OllamaConnectionTestOut,
    OllamaDiscoverRequest,
    OllamaDiscoveredModelOut,
    OllamaModelRegistration,
    OrganizationJoinRequestDecision,
    OrganizationJoinRequestOut,
    OrganizationOut,
    OrganizationSummaryOut,
    RegistrationRequest,
    UserOut,
)

logger = logging.getLogger(__name__)
DUMMY_PASSWORD_HASH = hash_password("invalid-login-timing-check")
UPLOAD_DIRECTORY = Path(__file__).resolve().parents[1] / "uploads"
ORGANIZATION_UPLOAD_DIRECTORY = UPLOAD_DIRECTORY / "organizations"
MAX_ORGANIZATION_LOGO_BYTES = 5 * 1024 * 1024
ALLOWED_LOGO_FORMATS = {
    "image/png": (".png", lambda data: data.startswith(b"\x89PNG\r\n\x1a\n")),
    "image/jpeg": (".jpg", lambda data: data.startswith(b"\xff\xd8\xff")),
    "image/webp": (
        ".webp",
        lambda data: data.startswith(b"RIFF") and data[8:12] == b"WEBP",
    ),
}


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> models.User:
    try:
        user_id = get_session_user_id(request.cookies.get(SESSION_COOKIE_NAME))
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503, detail="Authentication is not configured."
        ) from exc
    if user_id is None:
        raise HTTPException(status_code=401, detail="The session is invalid.")
    user = db.get(models.User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="The session is invalid.")
    return user


def get_optional_current_user(
    request: Request,
    db: Session,
) -> models.User | None:
    try:
        user_id = get_session_user_id(request.cookies.get(SESSION_COOKIE_NAME))
    except RuntimeError:
        return None
    if user_id is None:
        return None
    user = db.get(models.User, user_id)
    if user is None or not user.is_active:
        return None
    return user


def require_admin(
    request: Request,
    db: Session = Depends(get_db),
) -> models.User | None:
    configured_key = os.getenv("ADMIN_PANEL_KEY", "")
    supplied_key = request.headers.get("X-Admin-Key", "")
    if configured_key and supplied_key and hmac.compare_digest(
        supplied_key, configured_key
    ):
        return None

    user = get_current_user(request, db)
    if user.role != models.UserRole.ADMIN:
        raise HTTPException(
            status_code=403, detail="You are not allowed to access this resource."
        )
    return user


def verify_current_password(user: models.User, current_password: str) -> None:
    if not verify_password(current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="The current password is incorrect.")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None, None]:
    """Create starter tables when the API starts."""
    try:
        Base.metadata.create_all(bind=engine)
        install_database_constraints()
    except SQLAlchemyError:
        logger.warning(
            "PostgreSQL is unavailable during startup. Check DATABASE_URL in backend/.env; "
            "the API will start in degraded mode."
        )
    yield


app = FastAPI(title="AIStress API", version="0.1.0", lifespan=lifespan)
app.mount(
    "/media",
    StaticFiles(directory=str(UPLOAD_DIRECTORY), check_dir=False),
    name="media",
)


@app.exception_handler(SQLAlchemyError)
def database_error_handler(_: Request, exc: SQLAlchemyError) -> JSONResponse:
    original = exc.orig if isinstance(exc, DBAPIError) else None
    sqlstate = (
        getattr(original, "sqlstate", None)
        or getattr(original, "pgcode", None)
    )
    unavailable = (
        isinstance(exc, (OperationalError, InterfaceError))
        or bool(getattr(exc, "connection_invalidated", False))
        or (sqlstate is not None and sqlstate.startswith("08"))
    )
    logger.error(
        "Database operation failed (%s; SQLSTATE %s)",
        type(exc).__name__,
        sqlstate or "unknown",
    )
    if unavailable:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "detail": "PostgreSQL is unavailable. Check DATABASE_URL in backend/.env."
            },
        )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "A database operation failed. Please try again."},
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health", tags=["health"])
def health_check(db: Session = Depends(get_db)) -> dict[str, str]:
    """Report API and database availability."""
    try:
        db.execute(text("SELECT 1"))
        database_status = "connected"
    except SQLAlchemyError:
        database_status = "disconnected"
    return {"status": "ok", "database": database_status}


def ollama_metadata(item: dict, details: dict | None = None) -> dict:
    tag_details = item.get("details")
    if not isinstance(tag_details, dict):
        tag_details = {}
    show_details = details.get("details") if isinstance(details, dict) else {}
    if not isinstance(show_details, dict):
        show_details = {}
    capabilities = details.get("capabilities") if isinstance(details, dict) else []
    if not isinstance(capabilities, list):
        capabilities = []
    capability_aliases = {
        "completion": "text",
        "text": "text",
        "vision": "image",
        "image": "image",
        "audio": "audio",
        "speech": "audio",
        "video": "video",
        "tools": "tools",
        "embedding": "embeddings",
        "embeddings": "embeddings",
        "reasoning": "reasoning",
        "thinking": "reasoning",
    }
    capabilities = list(
        dict.fromkeys(
            capability_aliases[value.strip().lower()]
            for value in capabilities
            if isinstance(value, str) and value.strip().lower() in capability_aliases
        )
    )
    return {
        "family": show_details.get("family") or tag_details.get("family"),
        "parameter_size": show_details.get("parameter_size")
        or tag_details.get("parameter_size"),
        "model_format": show_details.get("format") or tag_details.get("format"),
        "quantization": show_details.get("quantization_level")
        or tag_details.get("quantization_level"),
        "capabilities": capabilities,
    }


def ollama_category(capabilities: list[str]) -> models.ModelCategory:
    capability_set = {value.lower() for value in capabilities}
    if "image" in capability_set:
        return models.ModelCategory.IMAGE
    if "audio" in capability_set:
        return models.ModelCategory.AUDIO
    if "video" in capability_set:
        return models.ModelCategory.VIDEO
    if "reasoning" in capability_set:
        return models.ModelCategory.ESPECIALIZADO_EN_RAZONAMIENTO
    return models.ModelCategory.CONVERSACIONAL


def model_catalog_item(model: models.AIModel) -> ModelCatalogOut:
    return ModelCatalogOut.model_validate(model)


# Categories ordered alphabetically by their English display label
# (Audio, Conversational, Image, Open source, Reasoning, Video).
MODEL_CATEGORY_SORT_ORDER = (
    models.ModelCategory.AUDIO,
    models.ModelCategory.CONVERSACIONAL,
    models.ModelCategory.IMAGE,
    models.ModelCategory.OPEN_SOURCE,
    models.ModelCategory.ESPECIALIZADO_EN_RAZONAMIENTO,
    models.ModelCategory.VIDEO,
)


def model_catalog_ordering(sort: str) -> tuple:
    """Ordering for the public catalog; every option falls back to name."""
    if sort == "provider":
        return (models.AIModel.provider, models.AIModel.name)
    if sort == "runtime":
        # Local (Ollama) models first, then external ones.
        return (
            case((models.AIModel.runtime == "OLLAMA", 0), else_=1),
            models.AIModel.name,
        )
    if sort == "category":
        return (
            case(
                {
                    category: position
                    for position, category in enumerate(MODEL_CATEGORY_SORT_ORDER)
                },
                value=models.AIModel.category,
                else_=len(MODEL_CATEGORY_SORT_ORDER),
            ),
            models.AIModel.name,
        )
    return (models.AIModel.name,)


def model_visibility_filter(user: models.User | None):
    visible_conditions = [models.AIModel.runtime != "OLLAMA"]
    if user is not None and user.role != models.UserRole.ADMIN:
        if user.org_id is not None:
            visible_conditions.append(
                models.AIModel.ollama_org_id == user.org_id
            )
        else:
            visible_conditions.append(
                models.AIModel.ollama_user_id == user.user_id
            )
    return or_(*visible_conditions)


@app.get(
    "/api/models",
    response_model=list[ModelCatalogOut],
    tags=["models"],
)
def list_active_models(
    request: Request,
    q: str | None = Query(default=None, max_length=160),
    provider: str | None = Query(default=None, max_length=120),
    category: models.ModelCategory | None = None,
    family: str | None = Query(default=None, max_length=120),
    parameter_size: str | None = Query(default=None, max_length=80),
    model_format: str | None = Query(default=None, max_length=80),
    capability: str | None = Query(default=None, max_length=80),
    sort: str = Query(default="name", pattern="^(name|provider|runtime|category)$"),
    db: Session = Depends(get_db),
) -> list[ModelCatalogOut]:
    user = get_optional_current_user(request, db)
    statement = select(models.AIModel).where(
        models.AIModel.is_active.is_(True),
        model_visibility_filter(user),
    )
    if q and q.strip():
        search = f"%{q.strip()}%"
        statement = statement.where(
            or_(
                models.AIModel.name.ilike(search),
                models.AIModel.provider.ilike(search),
                models.AIModel.description.ilike(search),
            )
        )
    if provider:
        statement = statement.where(models.AIModel.provider == provider)
    if category:
        statement = statement.where(models.AIModel.category == category)
    if family:
        statement = statement.where(models.AIModel.family == family)
    if parameter_size:
        statement = statement.where(models.AIModel.parameter_size == parameter_size)
    if model_format:
        statement = statement.where(models.AIModel.model_format == model_format)
    ordering = model_catalog_ordering(sort)
    items = list(db.scalars(statement.order_by(*ordering, models.AIModel.model_id)).all())
    if capability:
        requested = capability.casefold()
        items = [
            item
            for item in items
            if any(value.casefold() == requested for value in (item.capabilities or []))
        ]
    return [model_catalog_item(item) for item in items]


@app.get(
    "/api/models/status/external",
    response_model=ExternalModelStatusCollectionOut,
    tags=["models"],
)
def read_external_model_status(
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ExternalModelStatusCollectionOut:
    external_models = list(
        db.scalars(
            select(models.AIModel)
            .where(
                models.AIModel.is_active.is_(True),
                models.AIModel.runtime != "OLLAMA",
            )
            .order_by(models.AIModel.model_id)
        ).all()
    )
    owner_conditions = []
    if user.role != models.UserRole.ADMIN:
        # Personal configurations and, for organization members, the
        # configurations shared by an active organization.
        owner_conditions.append(models.Configuration.user_id == user.user_id)
        if user.org_id is not None:
            organization = db.get(models.Organization, user.org_id)
            if organization is not None and organization.is_active:
                owner_conditions.append(
                    models.Configuration.organization_id == user.org_id
                )
    configured_model_ids: set[int] = set()
    if owner_conditions and external_models:
        configured_model_ids = set(
            db.scalars(
                select(models.Configuration.model_id).where(
                    or_(*owner_conditions),
                    models.Configuration.model_id.in_(
                        [item.model_id for item in external_models]
                    ),
                )
            ).all()
        )
    return ExternalModelStatusCollectionOut(
        models=[
            ExternalModelStatusOut(
                model_id=item.model_id,
                configured=item.model_id in configured_model_ids,
            )
            for item in external_models
        ]
    )


@app.get(
    "/api/models/{model_id}",
    response_model=ModelCatalogOut,
    tags=["models"],
)
def read_active_model(
    model_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> ModelCatalogOut:
    item = db.get(models.AIModel, model_id)
    user = get_optional_current_user(request, db)
    if (
        item is None
        or not item.is_active
        or (
            item.runtime == "OLLAMA"
            and (
                user is None
                or user.role == models.UserRole.ADMIN
                or (
                    item.ollama_user_id != user.user_id
                    and (
                        user.org_id is None
                        or item.ollama_org_id != user.org_id
                    )
                )
            )
        )
    ):
        raise HTTPException(status_code=404, detail="Active model was not found.")
    return model_catalog_item(item)


@app.post(
    "/api/models/{model_id}/test-connection",
    response_model=OllamaConnectionTestOut,
    tags=["models"],
)
def test_ollama_model_connection(
    model_id: int,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OllamaConnectionTestOut:
    owner_user_id, owner_organization_id = api_configuration_owner(
        user, can_edit=False
    )
    owner_filter = (
        models.AIModel.ollama_org_id == owner_organization_id
        if owner_organization_id is not None
        else models.AIModel.ollama_user_id == owner_user_id
    )
    item = db.scalar(
        select(models.AIModel).where(
            models.AIModel.model_id == model_id,
            models.AIModel.runtime == "OLLAMA",
            models.AIModel.is_active.is_(True),
            owner_filter,
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Active Ollama model was not found.")
    if not item.ollama_base_url or not item.runtime_model_name:
        raise HTTPException(
            status_code=409, detail="The Ollama model connection is not configured."
        )

    started_at = time.perf_counter()
    try:
        result = ollama_generate(
            item.runtime_model_name,
            "Reply with one short sentence confirming that you can answer messages.",
            base_url=item.ollama_base_url,
            num_predict=32,
        )
    except OllamaUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail="Ollama could not complete a generation request for this model.",
        ) from exc

    response_text = result.get("response")
    if not isinstance(response_text, str) or not response_text.strip():
        raise HTTPException(
            status_code=502,
            detail=(
                "Ollama reached the model but returned no visible text. "
                "The model may not support visible text generation with this request."
            ),
        )
    return OllamaConnectionTestOut(
        model_id=item.model_id,
        connected=True,
        duration_ms=round((time.perf_counter() - started_at) * 1000),
        response=response_text.strip()[:500],
    )


@app.get("/api/models/status/ollama", tags=["models"])
def read_ollama_model_status(
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if user.role == models.UserRole.ADMIN:
        return {
            "server_available": True,
            "error": None,
            "models": [],
        }
    owner_user_id, owner_organization_id = api_configuration_owner(
        user, can_edit=False
    )
    owner_conditions = []
    if owner_user_id is not None:
        owner_conditions.append(models.AIModel.ollama_user_id == owner_user_id)
    if owner_organization_id is not None:
        owner_conditions.append(
            models.AIModel.ollama_org_id == owner_organization_id
        )
    if not owner_conditions:
        return {
            "server_available": True,
            "error": None,
            "models": [],
        }
    active_ollama_models = list(
        db.scalars(
            select(models.AIModel).where(
                models.AIModel.is_active.is_(True),
                models.AIModel.runtime == "OLLAMA",
                or_(*owner_conditions),
            )
        ).all()
    )
    installed_by_url = {}
    server_errors = False
    for base_url in {item.ollama_base_url for item in active_ollama_models}:
        if not base_url:
            installed_by_url[base_url] = set()
            server_errors = True
            continue
        try:
            installed_by_url[base_url] = {
                str(item.get("name", "")).casefold()
                for item in ollama_models(base_url=base_url)
            }
        except OllamaUnavailableError:
            installed_by_url[base_url] = set()
            server_errors = True
    return {
        "server_available": not server_errors,
        "error": "One or more Ollama servers are unavailable." if server_errors else None,
        "models": [
            {
                "model_id": item.model_id,
                "available": (item.runtime_model_name or "").casefold()
                in installed_by_url.get(item.ollama_base_url, set()),
            }
            for item in active_ollama_models
        ],
    }


@app.post(
    "/api/auth/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    tags=["authentication"],
)
def register(payload: RegistrationRequest, db: Session = Depends(get_db)) -> models.User:
    user = models.User(
        name=payload.name,
        email=str(payload.email).lower(),
        password_hash=hash_password(payload.password),
        role=models.UserRole.USER,
        organization=None,
        accessibility={},
        privacy_data={},
        is_active=True,
    )
    db.add(user)
    try:
        db.commit()
        db.refresh(user)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="The account could not be created. Check the details and try again.",
        ) from exc
    return user


@app.post("/api/auth/login", response_model=UserOut, tags=["authentication"])
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> models.User:
    email = str(payload.email).lower()
    user = db.scalar(select(models.User).where(models.User.email == email))
    stored_hash = user.password_hash if user is not None else DUMMY_PASSWORD_HASH
    password_is_valid = verify_password(payload.password, stored_hash)
    if user is None or not user.is_active or not password_is_valid:
        raise HTTPException(
            status_code=401, detail="The email or password is incorrect."
        )
    try:
        token = create_session_token(user.user_id)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503, detail="Authentication is not configured."
        ) from exc
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/",
    )
    return user


@app.get("/api/auth/me", response_model=UserOut, tags=["authentication"])
def read_current_user(
    user: models.User = Depends(get_current_user),
) -> models.User:
    return user


@app.post("/api/auth/logout", status_code=status.HTTP_204_NO_CONTENT, tags=["authentication"])
def logout(request: Request, response: Response) -> Response:
    response.status_code = status.HTTP_204_NO_CONTENT
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/",
    )
    return response


def organization_request_out(
    request: models.OrganizationJoinRequest,
) -> OrganizationJoinRequestOut:
    return OrganizationJoinRequestOut(
        request_id=request.request_id,
        organization_id=request.organization_id,
        organization_name=request.organization.name,
        status=request.status,
        requested_at=request.requested_at,
        decided_at=request.decided_at,
        decided_by_user_id=request.decided_by_user_id,
        user=request.user,
    )


async def store_organization_logo(logo: UploadFile | None) -> tuple[str, Path] | None:
    if logo is None:
        return None

    content = await logo.read(MAX_ORGANIZATION_LOGO_BYTES + 1)
    await logo.close()
    if len(content) > MAX_ORGANIZATION_LOGO_BYTES:
        raise HTTPException(status_code=413, detail="The logo cannot exceed 5 MiB.")
    if not content:
        raise HTTPException(status_code=422, detail="The logo file is empty.")

    format_details = ALLOWED_LOGO_FORMATS.get(logo.content_type or "")
    if format_details is None or not format_details[1](content):
        raise HTTPException(
            status_code=415,
            detail="The logo must be a valid PNG, JPEG, or WebP image.",
        )

    extension = format_details[0]
    filename = f"{uuid4().hex}{extension}"
    relative_path = f"organizations/{filename}"
    file_path = ORGANIZATION_UPLOAD_DIRECTORY / filename
    try:
        ORGANIZATION_UPLOAD_DIRECTORY.mkdir(parents=True, exist_ok=True)
        file_path.write_bytes(content)
    except OSError as exc:
        raise HTTPException(
            status_code=503, detail="The logo file could not be saved."
        ) from exc
    return relative_path, file_path


def remove_stored_logo(file_path: Path | None) -> None:
    if file_path is None:
        return
    try:
        file_path.unlink(missing_ok=True)
    except OSError:
        logger.exception("Could not remove an uncommitted organization logo.")


@app.put("/api/profile/account", response_model=UserOut, tags=["profile"])
def update_account(
    payload: AccountUpdate,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> models.User:
    if payload.new_password is not None and not verify_password(
        payload.current_password or "", user.password_hash
    ):
        raise HTTPException(status_code=400, detail="The current password is incorrect.")

    user.name = payload.name
    user.email = str(payload.email).lower()
    if payload.new_password is not None:
        user.password_hash = hash_password(payload.new_password)
    try:
        db.commit()
        db.refresh(user)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="That email address is already in use."
        ) from exc
    return user


@app.delete(
    "/api/profile/account",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["profile"],
)
def deactivate_account(
    payload: AccountDeactivationRequest,
    request: Request,
    response: Response,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="The current password is incorrect.")

    if user.org_id is not None and user.role == models.UserRole.MANAGER:
        active_managers = db.scalar(
            select(func.count())
            .select_from(models.User)
            .where(
                models.User.org_id == user.org_id,
                models.User.role == models.UserRole.MANAGER,
                models.User.is_active.is_(True),
            )
        )
        organization = db.get(models.Organization, user.org_id)
        if organization is not None and organization.is_active and active_managers <= 1:
            raise HTTPException(
                status_code=409,
                detail="Promote another manager or deactivate the organization before deactivating your account.",
            )

    now = datetime.now(timezone.utc)
    if user.org_id is not None:
        user.org_id = None
        if user.role == models.UserRole.MANAGER:
            user.role = models.UserRole.USER
    user.is_active = False
    db.execute(
        update(models.OrganizationJoinRequest)
        .where(
            models.OrganizationJoinRequest.user_id == user.user_id,
            models.OrganizationJoinRequest.status
            == models.OrganizationRequestStatus.PENDING,
        )
        .values(
            status=models.OrganizationRequestStatus.CANCELLED,
            decided_at=now,
            decided_by_user_id=None,
        )
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="The account could not be deactivated."
        ) from exc

    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/",
    )
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@app.get(
    "/api/users",
    response_model=list[UserOut],
    tags=["users"],
    dependencies=[Depends(require_admin)],
)
def list_users(db: Session = Depends(get_db)) -> list[models.User]:
    return list(
        db.scalars(select(models.User).order_by(models.User.name, models.User.user_id)).all()
    )


@app.get(
    "/api/organizations",
    response_model=list[OrganizationOut],
    tags=["organizations"],
    dependencies=[Depends(require_admin)],
)
def list_organizations(db: Session = Depends(get_db)) -> list[models.Organization]:
    statement = (
        select(models.Organization)
        .options(selectinload(models.Organization.members))
        .order_by(models.Organization.name, models.Organization.org_id)
    )
    return list(db.scalars(statement).all())


@app.post(
    "/api/profile/ollama/discover",
    response_model=list[OllamaDiscoveredModelOut],
    tags=["profile"],
)
def discover_profile_ollama_models(
    payload: OllamaDiscoverRequest,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OllamaDiscoveredModelOut]:
    require_editable_api_configuration(user, db)
    try:
        base_url = validate_ollama_base_url(payload.base_url)
    except OllamaUnavailableError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        discovered = ollama_models(base_url=base_url)
    except OllamaUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail="Could not connect to the Ollama server."
        ) from exc
    results = []
    for item in discovered:
        raw_name = item.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            continue
        metadata = ollama_metadata(item)
        results.append(
            OllamaDiscoveredModelOut(
                name=raw_name,
                size=item.get("size") if isinstance(item.get("size"), int) else None,
                modified_at=item.get("modified_at")
                if isinstance(item.get("modified_at"), str)
                else None,
                digest=item.get("digest") if isinstance(item.get("digest"), str) else None,
                family=metadata["family"],
                parameter_size=metadata["parameter_size"],
                model_format=metadata["model_format"],
                quantization=metadata["quantization"],
            )
        )
    return results


@app.get(
    "/api/profile/ollama/models",
    response_model=list[ModelCatalogOut],
    tags=["profile"],
)
def list_profile_ollama_models(
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ModelCatalogOut]:
    owner_user_id, owner_organization_id = api_configuration_owner(
        user, can_edit=False
    )
    owner_filter = (
        models.AIModel.ollama_org_id == owner_organization_id
        if owner_organization_id is not None
        else models.AIModel.ollama_user_id == owner_user_id
    )
    return [
        model_catalog_item(item)
        for item in db.scalars(
            select(models.AIModel)
            .where(models.AIModel.runtime == "OLLAMA", owner_filter)
            .order_by(models.AIModel.is_active.desc(), models.AIModel.name)
        ).all()
    ]


@app.post(
    "/api/profile/ollama/models",
    response_model=ModelCatalogOut,
    status_code=status.HTTP_201_CREATED,
    tags=["profile"],
)
def register_profile_ollama_model(
    payload: OllamaModelRegistration,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ModelCatalogOut:
    owner_user_id, owner_organization_id = require_editable_api_configuration(user, db)
    try:
        base_url = validate_ollama_base_url(payload.base_url)
    except OllamaUnavailableError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        discovered = ollama_models(base_url=base_url)
        item = next(
            (
                model
                for model in discovered
                if str(model.get("name", "")).casefold() == payload.name.casefold()
            ),
            None,
        )
        if item is None:
            raise HTTPException(
                status_code=404, detail="The selected model is not installed in Ollama."
            )
        details = ollama_model_details(payload.name, base_url=base_url)
    except OllamaUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail="Could not connect to the Ollama server."
        ) from exc

    owner_filter = (
        models.AIModel.ollama_org_id == owner_organization_id
        if owner_organization_id is not None
        else models.AIModel.ollama_user_id == owner_user_id
    )
    existing = db.scalar(
        select(models.AIModel).where(
            owner_filter,
            models.AIModel.runtime == "OLLAMA",
            models.AIModel.runtime_model_name.ilike(payload.name),
            models.AIModel.ollama_base_url == base_url,
        )
    )
    if existing is not None and existing.is_active:
        raise HTTPException(status_code=409, detail="This model is already in your Ollama list.")

    metadata = ollama_metadata(item, details)
    family = metadata["family"] or "Ollama"
    if existing is None:
        existing = models.AIModel(
            name=payload.name,
            version=str(item.get("digest", ""))[:12] or "latest",
            provider=family,
            runtime="OLLAMA",
            runtime_model_name=payload.name,
            ollama_base_url=base_url,
            ollama_user_id=owner_user_id,
            ollama_org_id=owner_organization_id,
            description=payload.description,
            family=family,
            parameter_size=metadata["parameter_size"],
            model_format=metadata["model_format"],
            quantization=metadata["quantization"],
            capabilities=metadata["capabilities"],
            category=ollama_category(metadata["capabilities"]),
            is_active=True,
        )
        db.add(existing)
    else:
        existing.name = payload.name
        existing.version = str(item.get("digest", ""))[:12] or "latest"
        existing.provider = family
        existing.description = payload.description
        existing.family = family
        existing.parameter_size = metadata["parameter_size"]
        existing.model_format = metadata["model_format"]
        existing.quantization = metadata["quantization"]
        existing.capabilities = metadata["capabilities"]
        existing.category = ollama_category(metadata["capabilities"])
        existing.is_active = True
    try:
        db.commit()
        db.refresh(existing)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="The Ollama model could not be registered."
        ) from exc
    return model_catalog_item(existing)


@app.patch(
    "/api/profile/ollama/models/{model_id}",
    response_model=ModelCatalogOut,
    tags=["profile"],
)
def update_profile_ollama_model(
    model_id: int,
    payload: ModelUpdate,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ModelCatalogOut:
    owner_user_id, owner_organization_id = require_editable_api_configuration(user, db)
    owner_filter = (
        models.AIModel.ollama_org_id == owner_organization_id
        if owner_organization_id is not None
        else models.AIModel.ollama_user_id == owner_user_id
    )
    item = db.scalar(
        select(models.AIModel).where(
            owner_filter,
            models.AIModel.model_id == model_id,
            models.AIModel.runtime == "OLLAMA",
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Ollama model was not found.")

    changes = payload.model_dump(exclude_unset=True)
    if "category" in changes:
        try:
            changes["category"] = models.ModelCategory(changes["category"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid model category.") from exc
    if changes.get("is_active") is True:
        try:
            installed_names = {
                str(model.get("name", "")).casefold()
                for model in ollama_models(base_url=item.ollama_base_url)
            }
        except OllamaUnavailableError as exc:
            raise HTTPException(
                status_code=503, detail="Could not connect to the Ollama server."
            ) from exc
        if (item.runtime_model_name or "").casefold() not in installed_names:
            raise HTTPException(
                status_code=409,
                detail="This model is not installed on its configured Ollama server.",
            )

    for field, value in changes.items():
        setattr(item, field, value)
    try:
        db.commit()
        db.refresh(item)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="The Ollama model could not be updated."
        ) from exc
    return model_catalog_item(item)


@app.get(
    "/api/admin/models",
    response_model=list[ModelCatalogOut],
    tags=["models"],
)
def list_all_models_for_admin(
    _: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[ModelCatalogOut]:
    items = db.scalars(
        select(models.AIModel)
        .where(models.AIModel.runtime != "OLLAMA")
        .order_by(
            models.AIModel.is_active.desc(),
            models.AIModel.provider,
            models.AIModel.name,
        )
    ).all()
    return [model_catalog_item(item) for item in items]


@app.post(
    "/api/admin/models",
    response_model=ModelCatalogOut,
    status_code=status.HTTP_201_CREATED,
    tags=["models"],
)
def create_external_model(
    payload: ExternalModelCreate,
    _: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ModelCatalogOut:
    try:
        category = models.ModelCategory(payload.category)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid model category.") from exc
    model = models.AIModel(
        name=payload.name,
        version=payload.version,
        provider=payload.provider,
        runtime=payload.runtime.upper(),
        description=payload.description,
        capabilities=[item.strip().lower() for item in payload.capabilities if item.strip()],
        parameter_size=payload.parameter_size,
        country=payload.country,
        year=payload.year,
        category=category,
        is_active=True,
    )
    db.add(model)
    try:
        db.commit()
        db.refresh(model)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="The model could not be created.") from exc
    return model_catalog_item(model)


@app.patch(
    "/api/admin/models/{model_id}",
    response_model=ModelCatalogOut,
    tags=["models"],
)
def update_model(
    model_id: int,
    payload: ModelUpdate,
    _: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ModelCatalogOut:
    model = db.get(models.AIModel, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Model was not found.")
    if model.runtime == "OLLAMA":
        raise HTTPException(
            status_code=404,
            detail="Ollama models are managed from API Configurations.",
        )
    changes = payload.model_dump(exclude_unset=True)
    if "category" in changes and changes["category"] is not None:
        if model.runtime == "OLLAMA":
            raise HTTPException(
                status_code=409,
                detail="Ollama model categories are derived from capabilities.",
            )
        try:
            changes["category"] = models.ModelCategory(changes["category"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid model category.") from exc
    if "capabilities" in changes and changes["capabilities"] is not None:
        changes["capabilities"] = [
            item.strip().lower() for item in changes["capabilities"] if item.strip()
        ]
    for field, value in changes.items():
        setattr(model, field, value)
    try:
        db.commit()
        db.refresh(model)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="The model could not be updated.") from exc
    return model_catalog_item(model)


@app.delete(
    "/api/admin/models/{model_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["models"],
)
def deactivate_model(
    model_id: int,
    _: models.User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    model = db.get(models.AIModel, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Model was not found.")
    if model.runtime == "OLLAMA":
        raise HTTPException(
            status_code=404,
            detail="Ollama models are managed from API Configurations.",
        )
    model.is_active = False
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="The model could not be deactivated.") from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get(
    "/api/profile/organization",
    response_model=OrganizationOut | None,
    tags=["profile"],
)
def read_profile_organization(
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrganizationOut | None:
    if user.org_id is None:
        return None
    organization = db.scalar(
        select(models.Organization)
        .where(models.Organization.org_id == user.org_id)
        .options(selectinload(models.Organization.members))
    )
    if organization is None:
        raise HTTPException(status_code=404, detail="Organization was not found.")
    result = OrganizationOut.model_validate(organization)
    if user.role == models.UserRole.MANAGER:
        pending = db.scalars(
            select(models.OrganizationJoinRequest)
            .where(
                models.OrganizationJoinRequest.organization_id == organization.org_id,
                models.OrganizationJoinRequest.status
                == models.OrganizationRequestStatus.PENDING,
            )
            .options(
                selectinload(models.OrganizationJoinRequest.user),
                selectinload(models.OrganizationJoinRequest.organization),
            )
            .order_by(models.OrganizationJoinRequest.requested_at)
        ).all()
        result.pending_requests = [organization_request_out(item) for item in pending]
    return result


@app.get(
    "/api/profile/organization/requests",
    response_model=list[OrganizationJoinRequestOut],
    tags=["profile"],
)
def list_my_organization_requests(
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrganizationJoinRequestOut]:
    requests = db.scalars(
        select(models.OrganizationJoinRequest)
        .where(models.OrganizationJoinRequest.user_id == user.user_id)
        .options(
            selectinload(models.OrganizationJoinRequest.user),
            selectinload(models.OrganizationJoinRequest.organization),
        )
        .order_by(models.OrganizationJoinRequest.requested_at.desc())
    ).all()
    return [organization_request_out(item) for item in requests]


@app.get(
    "/api/profile/organization/search",
    response_model=list[OrganizationSummaryOut],
    tags=["profile"],
)
def search_profile_organizations(
    q: str = Query(min_length=2, max_length=160),
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[models.Organization]:
    if user.role == models.UserRole.ADMIN:
        raise HTTPException(
            status_code=403, detail="ADMIN accounts cannot belong to organizations."
        )
    if user.org_id is not None:
        raise HTTPException(
            status_code=409, detail="You already belong to an organization."
        )
    query = q.strip()
    if len(query) < 2:
        raise HTTPException(
            status_code=422, detail="Enter at least two characters to search."
        )
    organizations = db.scalars(
        select(models.Organization).where(models.Organization.is_active.is_(True))
    ).all()
    normalized_query = query.casefold()
    ranked_results = []
    for organization in organizations:
        normalized_name = organization.name.casefold()
        similarity = SequenceMatcher(None, normalized_query, normalized_name).ratio()
        if normalized_query in normalized_name or similarity >= 0.35:
            ranked_results.append(
                (organization, normalized_query in normalized_name, similarity)
            )
    ranked_results.sort(
        key=lambda item: (not item[1], -item[2], item[0].name.casefold())
    )
    return [item[0] for item in ranked_results[:10]]


@app.post(
    "/api/profile/organization",
    response_model=OrganizationOut,
    status_code=status.HTTP_201_CREATED,
    tags=["profile"],
)
async def create_profile_organization(
    name: str = Form(min_length=1, max_length=160),
    description: str = Form(min_length=1),
    address: str = Form(min_length=1),
    logo: UploadFile | None = File(default=None),
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrganizationOut:
    if user.role != models.UserRole.USER or user.org_id is not None:
        raise HTTPException(
            status_code=409,
            detail="Only a user without an organization can create one.",
        )
    name, description, address = name.strip(), description.strip(), address.strip()
    if not name or not description or not address:
        raise HTTPException(
            status_code=422,
            detail="Name, description, and address are required.",
        )

    stored_logo = await store_organization_logo(logo)
    relative_logo_path, logo_file_path = stored_logo or (None, None)
    organization = models.Organization(
        name=name,
        description=description,
        address=address,
        logo_path=relative_logo_path,
    )
    db.add(organization)
    try:
        db.flush()
        db.execute(
            update(models.Configuration)
            .where(models.Configuration.user_id == user.user_id)
            .values(user_id=None, organization_id=organization.org_id)
            .execution_options(synchronize_session=False)
        )
        user.organization = organization
        user.role = models.UserRole.MANAGER
        db.commit()
        db.refresh(organization)
    except IntegrityError as exc:
        db.rollback()
        remove_stored_logo(logo_file_path)
        raise HTTPException(
            status_code=409,
            detail="An organization with that name already exists.",
        ) from exc
    except SQLAlchemyError:
        db.rollback()
        remove_stored_logo(logo_file_path)
        raise
    return OrganizationOut.model_validate(organization)


@app.post(
    "/api/profile/organization/requests/{organization_id}",
    response_model=OrganizationJoinRequestOut,
    status_code=status.HTTP_201_CREATED,
    tags=["profile"],
)
def request_organization_membership(
    organization_id: int,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrganizationJoinRequestOut:
    if user.role != models.UserRole.USER or user.org_id is not None:
        raise HTTPException(
            status_code=409,
            detail="Only a user without an organization can request to join one.",
        )
    organization = db.get(models.Organization, organization_id)
    if organization is None or not organization.is_active:
        raise HTTPException(status_code=404, detail="Organization was not found.")
    pending = db.scalar(
        select(models.OrganizationJoinRequest.request_id).where(
            models.OrganizationJoinRequest.organization_id == organization_id,
            models.OrganizationJoinRequest.user_id == user.user_id,
            models.OrganizationJoinRequest.status
            == models.OrganizationRequestStatus.PENDING,
        )
    )
    if pending is not None:
        raise HTTPException(
            status_code=409, detail="You already have a pending request."
        )

    join_request = models.OrganizationJoinRequest(
        organization_id=organization_id,
        user_id=user.user_id,
    )
    db.add(join_request)
    try:
        db.commit()
        db.refresh(join_request)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="The join request could not be created."
        ) from exc
    return organization_request_out(join_request)


@app.post(
    "/api/profile/organization/requests/{request_id}/decision",
    response_model=OrganizationJoinRequestOut,
    tags=["profile"],
)
def decide_organization_request(
    request_id: int,
    payload: OrganizationJoinRequestDecision,
    manager: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrganizationJoinRequestOut:
    if manager.role != models.UserRole.MANAGER or manager.org_id is None:
        raise HTTPException(
            status_code=403,
            detail="Only organization managers can decide on join requests.",
        )
    join_request = db.scalar(
        select(models.OrganizationJoinRequest)
        .where(models.OrganizationJoinRequest.request_id == request_id)
        .with_for_update()
        .options(
            selectinload(models.OrganizationJoinRequest.user),
            selectinload(models.OrganizationJoinRequest.organization),
        )
    )
    if join_request is None or join_request.organization_id != manager.org_id:
        raise HTTPException(status_code=404, detail="Join request was not found.")
    if join_request.status != models.OrganizationRequestStatus.PENDING:
        raise HTTPException(status_code=409, detail="The join request has already been resolved.")

    if payload.status == models.OrganizationRequestStatus.APPROVED:
        requester = db.scalar(
            select(models.User)
            .where(models.User.user_id == join_request.user_id)
            .with_for_update()
        )
        if (
            requester is None
            or not requester.is_active
            or requester.role != models.UserRole.USER
            or requester.org_id is not None
        ):
            raise HTTPException(
                status_code=409,
                detail="The user can no longer join this organization.",
            )
        db.execute(
            delete(models.Configuration).where(
                models.Configuration.user_id == requester.user_id
            )
        )
        requester.organization = join_request.organization
        requester.role = models.UserRole.USER

    decided_at = datetime.now(timezone.utc)
    join_request.status = payload.status
    join_request.decided_at = decided_at
    join_request.decided_by_user_id = manager.user_id
    if payload.status == models.OrganizationRequestStatus.APPROVED:
        db.execute(
            update(models.OrganizationJoinRequest)
            .where(
                models.OrganizationJoinRequest.user_id == join_request.user_id,
                models.OrganizationJoinRequest.request_id != join_request.request_id,
                models.OrganizationJoinRequest.status
                == models.OrganizationRequestStatus.PENDING,
            )
            .values(
                status=models.OrganizationRequestStatus.CANCELLED,
                decided_at=decided_at,
                decided_by_user_id=None,
            )
        )
    try:
        db.commit()
        db.refresh(join_request)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="The join request could not be resolved.",
        ) from exc
    return organization_request_out(join_request)


@app.post(
    "/api/profile/organization/members/{user_id}/manager",
    response_model=UserOut,
    tags=["profile"],
)
def promote_organization_manager(
    user_id: int,
    payload: CurrentPasswordRequest,
    manager: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> models.User:
    if manager.role != models.UserRole.MANAGER or manager.org_id is None:
        raise HTTPException(
            status_code=403,
            detail="Only organization managers can promote members.",
        )
    verify_current_password(manager, payload.current_password)
    member = db.scalar(
        select(models.User)
        .where(models.User.user_id == user_id)
        .with_for_update()
    )
    if member is None or member.org_id != manager.org_id:
        raise HTTPException(status_code=404, detail="Member was not found.")
    if member.role == models.UserRole.MANAGER:
        raise HTTPException(status_code=409, detail="The user is already a manager.")
    if member.role != models.UserRole.USER or not member.is_active:
        raise HTTPException(
            status_code=409, detail="Only active users can be promoted."
        )

    member.role = models.UserRole.MANAGER
    try:
        db.commit()
        db.refresh(member)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="The member could not be promoted to manager."
        ) from exc
    return member


@app.post(
    "/api/profile/organization/members/{user_id}/user",
    response_model=UserOut,
    tags=["profile"],
)
def demote_organization_manager(
    user_id: int,
    payload: CurrentPasswordRequest,
    manager: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> models.User:
    if manager.role != models.UserRole.MANAGER or manager.org_id is None:
        raise HTTPException(
            status_code=403,
            detail="Only organization managers can change member roles.",
        )
    verify_current_password(manager, payload.current_password)
    if user_id == manager.user_id:
        raise HTTPException(
            status_code=409, detail="You cannot remove your own manager role here."
        )
    member = db.scalar(
        select(models.User)
        .where(models.User.user_id == user_id)
        .with_for_update()
    )
    if member is None or member.org_id != manager.org_id:
        raise HTTPException(status_code=404, detail="Member was not found.")
    if member.role != models.UserRole.MANAGER:
        raise HTTPException(status_code=409, detail="The user is not a manager.")
    active_managers = db.scalar(
        select(func.count())
        .select_from(models.User)
        .where(
            models.User.org_id == manager.org_id,
            models.User.role == models.UserRole.MANAGER,
            models.User.is_active.is_(True),
        )
    )
    organization = db.get(models.Organization, manager.org_id)
    if organization is not None and organization.is_active and active_managers <= 1:
        raise HTTPException(
            status_code=409,
            detail="The organization must retain at least one active manager.",
        )
    member.role = models.UserRole.USER
    try:
        db.commit()
        db.refresh(member)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="The manager role could not be removed."
        ) from exc
    return member


@app.delete(
    "/api/profile/organization/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["profile"],
)
def remove_organization_member(
    user_id: int,
    payload: CurrentPasswordRequest,
    manager: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    if manager.role != models.UserRole.MANAGER or manager.org_id is None:
        raise HTTPException(
            status_code=403,
            detail="Only organization managers can remove members.",
        )
    verify_current_password(manager, payload.current_password)
    member = db.scalar(
        select(models.User)
        .where(models.User.user_id == user_id)
        .with_for_update()
    )
    if member is None or member.org_id != manager.org_id:
        raise HTTPException(status_code=404, detail="Member was not found.")
    if member.role != models.UserRole.USER:
        raise HTTPException(
            status_code=409,
            detail="Only members with the USER role can be removed.",
        )

    member.org_id = None
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="The member could not be removed."
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def api_configuration_owner(
    user: models.User,
    *,
    can_edit: bool,
) -> tuple[int | None, int | None]:
    if user.role == models.UserRole.ADMIN:
        raise HTTPException(
            status_code=403,
            detail="API configurations are not available to ADMIN accounts.",
        )
    if user.org_id is not None:
        if user.role == models.UserRole.MANAGER or (
            user.role == models.UserRole.USER and not can_edit
        ):
            return None, user.org_id
        raise HTTPException(
            status_code=403, detail="You are not allowed to manage API configurations."
        )
    if user.role == models.UserRole.USER:
        return user.user_id, None
    raise HTTPException(
        status_code=403, detail="You are not allowed to manage API configurations."
    )


def require_editable_api_configuration(
    user: models.User, db: Session
) -> tuple[int | None, int | None]:
    owner_user_id, owner_organization_id = api_configuration_owner(user, can_edit=True)
    if owner_organization_id is not None:
        organization = db.get(models.Organization, owner_organization_id)
        if organization is None or not organization.is_active:
            raise HTTPException(status_code=409, detail="The organization is not active.")
    return owner_user_id, owner_organization_id


def api_configuration_out(
    configuration: models.Configuration,
    *,
    hide_settings: bool = False,
) -> APIConfigurationOut:
    model = configuration.model
    return APIConfigurationOut(
        configuration_id=configuration.configuration_id,
        model_id=configuration.model_id,
        model_name=model.name,
        provider=model.provider,
        endpoint=None if hide_settings else configuration.endpoint,
        temperature=None if hide_settings else configuration.temperature,
        max_tokens=None if hide_settings else configuration.max_tokens,
        has_credentials=not hide_settings and bool(configuration.credentials),
        runtime=model.runtime,
    )


@app.get(
    "/api/profile/api-configurations",
    response_model=APIConfigurationCollectionOut,
    tags=["profile"],
)
def read_api_configurations(
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> APIConfigurationCollectionOut:
    owner_user_id, owner_organization_id = api_configuration_owner(
        user,
        can_edit=user.role != models.UserRole.USER or user.org_id is None,
    )
    if owner_organization_id is not None:
        organization = db.get(models.Organization, owner_organization_id)
        if organization is None or not organization.is_active:
            raise HTTPException(status_code=409, detail="The organization is not active.")

    model_visibility_conditions = [models.AIModel.runtime != "OLLAMA"]
    if owner_user_id is not None:
        model_visibility_conditions.append(
            models.AIModel.ollama_user_id == owner_user_id
        )
    if owner_organization_id is not None:
        model_visibility_conditions.append(
            models.AIModel.ollama_org_id == owner_organization_id
        )
    available_models = list(
        db.scalars(
            select(models.AIModel)
            .where(
                models.AIModel.is_active.is_(True),
                or_(*model_visibility_conditions),
            )
            .order_by(models.AIModel.provider, models.AIModel.name)
        ).all()
    )
    owner_filter = (
        models.Configuration.organization_id == owner_organization_id
        if owner_organization_id is not None
        else models.Configuration.user_id == owner_user_id
    )
    configurations = list(
        db.scalars(
            select(models.Configuration)
            .join(models.Configuration.model)
            .where(
                owner_filter,
                models.AIModel.is_active.is_(True),
                models.AIModel.runtime != "OLLAMA",
            )
            .options(selectinload(models.Configuration.model))
            .order_by(models.AIModel.provider, models.AIModel.name)
        ).all()
    )
    hide_settings = user.role == models.UserRole.USER and user.org_id is not None
    return APIConfigurationCollectionOut(
        models=[APIModelOut.model_validate(model) for model in available_models],
        configurations=[
            api_configuration_out(configuration, hide_settings=hide_settings)
            for configuration in configurations
        ],
    )


@app.post(
    "/api/profile/api-configurations/{model_id}",
    response_model=APIConfigurationOut,
    status_code=status.HTTP_201_CREATED,
    tags=["profile"],
)
def create_api_configuration(
    model_id: int,
    payload: APIConfigurationCreate,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> APIConfigurationOut:
    owner_user_id, owner_organization_id = require_editable_api_configuration(user, db)
    model = db.get(models.AIModel, model_id)
    if model is None or not model.is_active:
        raise HTTPException(status_code=404, detail="Active model was not found.")
    if model.runtime == "OLLAMA":
        raise HTTPException(
            status_code=409,
            detail="Ollama models do not require API configurations.",
        )
    owner_filter = (
        models.Configuration.organization_id == owner_organization_id
        if owner_organization_id is not None
        else models.Configuration.user_id == owner_user_id
    )
    existing = db.scalar(
        select(models.Configuration).where(
            owner_filter, models.Configuration.model_id == model_id
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=409, detail="This model is already configured."
        )
    credentials = None
    if payload.credentials is not None:
        try:
            credentials = encrypt_credentials(payload.credentials)
        except RuntimeError as exc:
            raise HTTPException(
                status_code=503, detail="Credential encryption is not configured."
            ) from exc

    configuration = models.Configuration(
        user_id=owner_user_id,
        organization_id=owner_organization_id,
        model_id=model_id,
        credentials=credentials,
        endpoint=payload.endpoint,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
    )
    db.add(configuration)
    try:
        db.commit()
        db.refresh(configuration)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="This model is already configured."
        ) from exc
    configuration.model = model
    return api_configuration_out(configuration)


@app.put(
    "/api/profile/api-configurations/{model_id}",
    response_model=APIConfigurationOut,
    tags=["profile"],
)
def update_api_configuration(
    model_id: int,
    payload: APIConfigurationUpdate,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> APIConfigurationOut:
    owner_user_id, owner_organization_id = require_editable_api_configuration(user, db)
    owner_filter = (
        models.Configuration.organization_id == owner_organization_id
        if owner_organization_id is not None
        else models.Configuration.user_id == owner_user_id
    )
    configuration = db.scalar(
        select(models.Configuration)
        .where(owner_filter, models.Configuration.model_id == model_id)
        .options(selectinload(models.Configuration.model))
        .with_for_update()
    )
    if configuration is None:
        raise HTTPException(status_code=404, detail="Configuration was not found.")
    if configuration.model.runtime == "OLLAMA":
        raise HTTPException(
            status_code=409,
            detail="Ollama models do not require API configurations.",
        )
    if payload.credentials is not None:
        try:
            configuration.credentials = encrypt_credentials(payload.credentials)
        except RuntimeError as exc:
            raise HTTPException(
                status_code=503, detail="Credential encryption is not configured."
            ) from exc
    configuration.endpoint = payload.endpoint
    configuration.temperature = payload.temperature
    configuration.max_tokens = payload.max_tokens
    try:
        db.commit()
        db.refresh(configuration)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="The configuration could not be updated."
        ) from exc
    return api_configuration_out(configuration)


@app.delete(
    "/api/profile/organization",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["profile"],
)
def deactivate_profile_organization(
    payload: CurrentPasswordRequest,
    response: Response,
    manager: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    if manager.role != models.UserRole.MANAGER or manager.org_id is None:
        raise HTTPException(
            status_code=403,
            detail="Only organization managers can deactivate their organization.",
        )
    verify_current_password(manager, payload.current_password)
    organization = db.scalar(
        select(models.Organization)
        .where(models.Organization.org_id == manager.org_id)
        .with_for_update()
    )
    if organization is None or not organization.is_active:
        raise HTTPException(status_code=404, detail="Active organization was not found.")

    now = datetime.now(timezone.utc)
    organization.is_active = False
    db.execute(
        update(models.User)
        .where(models.User.org_id == organization.org_id)
        .values(
            org_id=None,
            role=case(
                (models.User.role == models.UserRole.MANAGER, models.UserRole.USER),
                else_=models.User.role,
            ),
        )
        .execution_options(synchronize_session=False)
    )
    db.execute(
        update(models.OrganizationJoinRequest)
        .where(
            models.OrganizationJoinRequest.organization_id == organization.org_id,
            models.OrganizationJoinRequest.status
            == models.OrganizationRequestStatus.PENDING,
        )
        .values(
            status=models.OrganizationRequestStatus.CANCELLED,
            decided_at=now,
            decided_by_user_id=None,
        )
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="The organization could not be deactivated."
        ) from exc
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
