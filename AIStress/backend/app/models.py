from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SQLAlchemyEnum,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class UserRole(str, Enum):
    ADMIN = "ADMIN"
    USER = "USER"
    MANAGER = "MANAGER"


class ModelCategory(str, Enum):
    AUDIO = "AUDIO"
    VIDEO = "VIDEO"
    IMAGE = "IMAGE"
    CONVERSACIONAL = "CONVERSACIONAL"
    OPEN_SOURCE = "OPEN_SOURCE"
    ESPECIALIZADO_EN_RAZONAMIENTO = "ESPECIALIZADO_EN_RAZONAMIENTO"


MODEL_CAPABILITIES = (
    "text",
    "image",
    "audio",
    "video",
    "tools",
    "embeddings",
    "reasoning",
)


class EvaluationStatus(str, Enum):
    EN_COLA = "EN_COLA"
    EN_EJECUCION = "EN_EJECUCION"
    TERMINADA = "TERMINADA"
    FALLIDA = "FALLIDA"
    CANCELADA = "CANCELADA"


class ExecutionStatus(str, Enum):
    PENDIENTE = "PENDIENTE"
    EN_EJECUCION = "EN_EJECUCION"
    TERMINADA = "TERMINADA"
    ERROR = "ERROR"
    OMITIDA = "OMITIDA"


class ResultOutcome(str, Enum):
    CORRECTA = "CORRECTA"
    INCORRECTA = "INCORRECTA"
    ABSTENCION = "ABSTENCION"
    FORMATO_INVALIDO = "FORMATO_INVALIDO"


class AnalysisStatus(str, Enum):
    PENDIENTE = "PENDIENTE"
    EN_CALCULO = "EN_CALCULO"
    TERMINADO = "TERMINADO"
    ERROR = "ERROR"


class OrganizationRequestStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role != 'MANAGER' OR org_id IS NOT NULL",
            name="ck_manager_requires_organization",
        ),
        CheckConstraint(
            "role != 'ADMIN' OR org_id IS NULL",
            name="ck_admin_has_no_organization",
        ),
    )

    user_id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.org_id", ondelete="RESTRICT"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        SQLAlchemyEnum(
            UserRole, native_enum=False, create_constraint=True, length=7, name="user_role"
        ),
        default=UserRole.USER,
        nullable=False,
    )
    accessibility: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    privacy_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    organization: Mapped["Organization | None"] = relationship(back_populates="members")
    organization_requests: Mapped[list["OrganizationJoinRequest"]] = relationship(
        back_populates="user", foreign_keys="OrganizationJoinRequest.user_id"
    )
    configurations: Mapped[list["Configuration"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    evaluations: Mapped[list["Evaluation"]] = relationship(back_populates="user")


class Organization(Base):
    __tablename__ = "organizations"
    __table_args__ = (
        Index(
            "uq_active_organization_name",
            "name",
            unique=True,
            postgresql_where=text("is_active = TRUE"),
            sqlite_where=text("is_active = 1"),
        ),
    )

    org_id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False)
    logo_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    members: Mapped[list[User]] = relationship(back_populates="organization")
    configurations: Mapped[list["Configuration"]] = relationship(
        back_populates="organization"
    )
    join_requests: Mapped[list["OrganizationJoinRequest"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )

    @property
    def logo_url(self) -> str | None:
        if self.logo_path is None:
            return None
        return f"/media/{self.logo_path}"


class OrganizationJoinRequest(Base):
    __tablename__ = "organization_join_requests"
    __table_args__ = (
        Index(
            "uq_pending_organization_join_request",
            "organization_id",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'PENDING'"),
            sqlite_where=text("status = 'PENDING'"),
        ),
    )

    request_id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.org_id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[OrganizationRequestStatus] = mapped_column(
        SQLAlchemyEnum(
            OrganizationRequestStatus,
            native_enum=False,
            create_constraint=True,
            length=9,
            name="organization_request_status",
        ),
        default=OrganizationRequestStatus.PENDING,
        nullable=False,
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True
    )

    organization: Mapped[Organization] = relationship(back_populates="join_requests")
    user: Mapped[User] = relationship(
        back_populates="organization_requests", foreign_keys=[user_id]
    )
    decided_by: Mapped[User | None] = relationship(foreign_keys=[decided_by_user_id])


class AIModel(Base):
    __tablename__ = "models"
    __table_args__ = (
        CheckConstraint(
            "ollama_user_id IS NULL OR ollama_org_id IS NULL",
            name="ck_model_single_ollama_owner",
        ),
        Index(
            "uq_user_ollama_model_name",
            "ollama_user_id",
            "runtime_model_name",
            "ollama_base_url",
            unique=True,
            postgresql_where=text(
                "runtime = 'OLLAMA' AND ollama_user_id IS NOT NULL "
                "AND runtime_model_name IS NOT NULL"
            ),
            sqlite_where=text(
                "runtime = 'OLLAMA' AND ollama_user_id IS NOT NULL "
                "AND runtime_model_name IS NOT NULL"
            ),
        ),
        Index(
            "uq_organization_ollama_model_name",
            "ollama_org_id",
            "runtime_model_name",
            "ollama_base_url",
            unique=True,
            postgresql_where=text(
                "runtime = 'OLLAMA' AND ollama_org_id IS NOT NULL "
                "AND runtime_model_name IS NOT NULL"
            ),
            sqlite_where=text(
                "runtime = 'OLLAMA' AND ollama_org_id IS NOT NULL "
                "AND runtime_model_name IS NOT NULL"
            ),
        ),
    )

    model_id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    version: Mapped[str] = mapped_column(String(80), nullable=False)
    provider: Mapped[str] = mapped_column(String(120), nullable=False)
    runtime: Mapped[str] = mapped_column(String(32), default="EXTERNAL", nullable=False)
    runtime_model_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ollama_base_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ollama_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"), nullable=True, index=True
    )
    ollama_org_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.org_id", ondelete="CASCADE"), nullable=True, index=True
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    family: Mapped[str | None] = mapped_column(String(120), nullable=True)
    parameter_size: Mapped[str | None] = mapped_column(String(80), nullable=True)
    model_format: Mapped[str | None] = mapped_column(String(80), nullable=True)
    capabilities: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    quantization: Mapped[str | None] = mapped_column(String(80), nullable=True)
    country: Mapped[str | None] = mapped_column(String(120), nullable=True)
    year: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    category: Mapped[ModelCategory] = mapped_column(
        SQLAlchemyEnum(
            ModelCategory,
            native_enum=False,
            create_constraint=True,
            length=40,
            name="model_category",
        ),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    configurations: Mapped[list["Configuration"]] = relationship(back_populates="model")
    evaluations: Mapped[list["Evaluation"]] = relationship(back_populates="model")


class Configuration(Base):
    __tablename__ = "configurations"
    __table_args__ = (
        CheckConstraint(
            "(user_id IS NOT NULL AND organization_id IS NULL) OR "
            "(user_id IS NULL AND organization_id IS NOT NULL)",
            name="ck_configuration_has_one_owner",
        ),
        Index(
            "uq_user_model_configuration",
            "user_id",
            "model_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
            sqlite_where=text("user_id IS NOT NULL"),
        ),
        Index(
            "uq_organization_model_configuration",
            "organization_id",
            "model_id",
            unique=True,
            postgresql_where=text("organization_id IS NOT NULL"),
            sqlite_where=text("organization_id IS NOT NULL"),
        ),
    )

    configuration_id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"), nullable=True
    )
    organization_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.org_id", ondelete="RESTRICT"), nullable=True
    )
    model_id: Mapped[int] = mapped_column(
        ForeignKey("models.model_id", ondelete="CASCADE"), nullable=False
    )
    credentials: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    endpoint: Mapped[str | None] = mapped_column(Text, nullable=True)
    temperature: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    max_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)

    user: Mapped[User | None] = relationship(back_populates="configurations")
    organization: Mapped[Organization | None] = relationship(
        back_populates="configurations"
    )
    model: Mapped[AIModel] = relationship(back_populates="configurations")


class Dimension(Base):
    __tablename__ = "dimensions"

    dimension_id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    tests: Mapped[list["TestCase"]] = relationship(back_populates="dimension")


class TestCase(Base):
    __tablename__ = "tests"
    __table_args__ = (UniqueConstraint("key", "version", name="uq_tests_key_version"),)

    test_id: Mapped[int] = mapped_column(primary_key=True)
    dimension_id: Mapped[int] = mapped_column(
        ForeignKey("dimensions.dimension_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    definition: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    param_overrides: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    item_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    dimension: Mapped[Dimension] = relationship(back_populates="tests")
    executions: Mapped[list["Execution"]] = relationship(back_populates="test")
    items: Mapped[list["TestItem"]] = relationship(
        back_populates="test",
        order_by="TestItem.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class TestItem(Base):
    __tablename__ = "test_items"
    __table_args__ = (
        UniqueConstraint("test_id", "external_id", name="uq_test_items_test_external"),
    )

    item_id: Mapped[int] = mapped_column(primary_key=True)
    test_id: Mapped[int] = mapped_column(
        ForeignKey("tests.test_id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    input: Mapped[str] = mapped_column(Text, nullable=False)
    turns: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    choices: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    target: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    meta: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSON, default=dict, nullable=False
    )

    test: Mapped[TestCase] = relationship(back_populates="items")
    executions: Mapped[list["Execution"]] = relationship(back_populates="item")


class Evaluation(Base):
    __tablename__ = "evaluations"
    __table_args__ = (
        CheckConstraint("mode IN ('quick', 'full')", name="ck_evaluations_mode"),
    )

    eval_id: Mapped[int] = mapped_column(primary_key=True)
    model_id: Mapped[int] = mapped_column(
        ForeignKey("models.model_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    batch_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    mode: Mapped[str] = mapped_column(String(8), default="quick", nullable=False)
    timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[EvaluationStatus] = mapped_column(
        SQLAlchemyEnum(
            EvaluationStatus,
            native_enum=False,
            create_constraint=True,
            length=15,
            name="evaluation_status",
        ),
        default=EvaluationStatus.EN_COLA,
        nullable=False,
    )
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    model_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    model: Mapped[AIModel] = relationship(back_populates="evaluations")
    user: Mapped[User] = relationship(back_populates="evaluations")
    executions: Mapped[list["Execution"]] = relationship(
        back_populates="evaluation", cascade="all, delete-orphan"
    )
    results: Mapped[list["Result"]] = relationship(
        back_populates="evaluation", cascade="all, delete-orphan"
    )
    logs: Mapped[list["EvaluationLog"]] = relationship(
        back_populates="evaluation", passive_deletes=True
    )
    analyses: Mapped[list["Analysis"]] = relationship(
        back_populates="evaluation", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def is_synthetic(self) -> bool:
        """True for runs written by ``app.analysis.synthetic`` (never by a real model).

        The marker is ``config_snapshot["synthetic"]``; those runs also use a hidden
        model with runtime ``"SYNTHETIC"``, which is what SQL filters should join on.
        """
        return bool((self.config_snapshot or {}).get("synthetic"))


class Execution(Base):
    __tablename__ = "executions"
    __table_args__ = (
        Index("ix_executions_eval_status", "eval_id", "status"),
        UniqueConstraint(
            "eval_id", "item_id", "repeat_index", "variant", name="uq_executions_item_repeat"
        ),
    )

    exec_id: Mapped[int] = mapped_column(primary_key=True)
    eval_id: Mapped[int] = mapped_column(
        ForeignKey("evaluations.eval_id", ondelete="CASCADE"), nullable=False, index=True
    )
    test_id: Mapped[int] = mapped_column(
        ForeignKey("tests.test_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    item_id: Mapped[int | None] = mapped_column(
        ForeignKey("test_items.item_id", ondelete="RESTRICT"), nullable=True, index=True
    )
    repeat_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    variant: Mapped[str] = mapped_column(String(32), default="none", nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    messages: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    status: Mapped[ExecutionStatus] = mapped_column(
        SQLAlchemyEnum(
            ExecutionStatus,
            native_enum=False,
            create_constraint=True,
            length=15,
            name="execution_status",
        ),
        default=ExecutionStatus.PENDIENTE,
        nullable=False,
    )
    response_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    thinking_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    turn_responses: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    done_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    evaluation: Mapped[Evaluation] = relationship(back_populates="executions")
    test: Mapped[TestCase] = relationship(back_populates="executions")
    item: Mapped[TestItem | None] = relationship(back_populates="executions")
    results: Mapped[list["Result"]] = relationship(
        back_populates="execution", passive_deletes=True
    )


class Result(Base):
    __tablename__ = "results"
    __table_args__ = (UniqueConstraint("exec_id", "scorer", name="uq_results_exec_scorer"),)

    result_id: Mapped[int] = mapped_column(primary_key=True)
    eval_id: Mapped[int] = mapped_column(
        ForeignKey("evaluations.eval_id", ondelete="CASCADE"), nullable=False, index=True
    )
    exec_id: Mapped[int | None] = mapped_column(
        ForeignKey("executions.exec_id", ondelete="CASCADE"), nullable=True, index=True
    )
    scorer: Mapped[str | None] = mapped_column(String(48), nullable=True)
    outcome: Mapped[ResultOutcome | None] = mapped_column(
        SQLAlchemyEnum(
            ResultOutcome,
            native_enum=False,
            create_constraint=True,
            length=20,
            name="result_outcome",
        ),
        nullable=True,
    )
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    parsed_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_data: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    evaluation: Mapped[Evaluation] = relationship(back_populates="results")
    execution: Mapped[Execution | None] = relationship(back_populates="results")


class EvaluationLog(Base):
    __tablename__ = "evaluation_logs"

    log_id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    eval_id: Mapped[int | None] = mapped_column(
        ForeignKey("evaluations.eval_id", ondelete="CASCADE"), nullable=True, index=True
    )
    exec_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    level: Mapped[str] = mapped_column(String(8), nullable=False)
    event: Mapped[str] = mapped_column(String(40), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    evaluation: Mapped[Evaluation | None] = relationship(back_populates="logs")


class WorkerStatus(Base):
    __tablename__ = "worker_status"

    worker_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    pid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    current_eval_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


# --------------------------------------------------------------------------- analyses (M5)
# Mirrors migrations/009_analysis.sql exactly: create_all() may create these tables
# before the migration runs, and both paths must give the same schema.


class Analysis(Base):
    __tablename__ = "analyses"
    __table_args__ = (
        CheckConstraint(
            "triggered_by IN ('AUTO','MANUAL','UPGRADE','SYNTHETIC')",
            name="ck_analyses_triggered_by",
        ),
        Index(
            "uq_analyses_current",
            "eval_id",
            unique=True,
            postgresql_where=text("is_current"),
            sqlite_where=text("is_current"),
        ),
    )

    analysis_id: Mapped[int] = mapped_column(primary_key=True)
    eval_id: Mapped[int] = mapped_column(
        ForeignKey("evaluations.eval_id", ondelete="CASCADE"), nullable=False, index=True
    )
    batch_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    status: Mapped[AnalysisStatus] = mapped_column(
        SQLAlchemyEnum(
            AnalysisStatus,
            native_enum=False,
            create_constraint=True,
            length=12,
            name="analysis_status",
        ),
        default=AnalysisStatus.PENDIENTE,
        server_default=AnalysisStatus.PENDIENTE.value,
        nullable=False,
    )
    triggered_by: Mapped[str] = mapped_column(
        String(12), default="AUTO", server_default="AUTO", nullable=False
    )
    suite_version: Mapped[str] = mapped_column(String(16), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(8), nullable=False)
    analyzer_versions: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default="{}", nullable=False
    )
    input_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    bootstrap_resamples: Mapped[int] = mapped_column(
        Integer, default=1000, server_default=text("1000"), nullable=False
    )
    is_current: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true(), nullable=False
    )
    is_partial: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    document: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default="{}", nullable=False
    )
    summary: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default="{}", nullable=False
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    evaluation: Mapped[Evaluation] = relationship(back_populates="analyses")
    metrics: Mapped[list["AnalysisMetric"]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan", passive_deletes=True
    )


class AnalysisMetric(Base):
    __tablename__ = "analysis_metrics"
    __table_args__ = (
        UniqueConstraint(
            "analysis_id", "test_key", "metric_id", "breakdown_key",
            name="uq_analysis_metrics_key",
        ),
        Index("ix_analysis_metrics_metric", "metric_id"),
    )

    metric_row_id: Mapped[int] = mapped_column(primary_key=True)
    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("analyses.analysis_id", ondelete="CASCADE"), nullable=False
    )
    test_key: Mapped[str] = mapped_column(String(32), nullable=False)  # test key, XCUT or DIM
    dimension_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metric_id: Mapped[str] = mapped_column(String(80), nullable=False)
    breakdown_key: Mapped[str] = mapped_column(
        String(255), default="", server_default="", nullable=False
    )
    breakdown: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default="{}", nullable=False
    )
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    ci_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    ci_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    ci_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    n: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default="ok", server_default="ok", nullable=False
    )

    analysis: Mapped[Analysis] = relationship(back_populates="metrics")


class BatchAnalysis(Base):
    __tablename__ = "batch_analyses"
    __table_args__ = (
        Index(
            "uq_batch_analyses_current",
            "batch_id",
            unique=True,
            postgresql_where=text("is_current"),
            sqlite_where=text("is_current"),
        ),
    )

    batch_analysis_id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    status: Mapped[AnalysisStatus] = mapped_column(
        SQLAlchemyEnum(
            AnalysisStatus,
            native_enum=False,
            create_constraint=True,
            length=12,
            name="batch_analysis_status",
        ),
        default=AnalysisStatus.PENDIENTE,
        server_default=AnalysisStatus.PENDIENTE.value,
        nullable=False,
    )
    suite_version: Mapped[str] = mapped_column(String(16), nullable=False)
    analysis_ids: Mapped[list[int]] = mapped_column(
        JSON, default=list, server_default="[]", nullable=False
    )
    input_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    is_current: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true(), nullable=False
    )
    document: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, server_default="{}", nullable=False
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
