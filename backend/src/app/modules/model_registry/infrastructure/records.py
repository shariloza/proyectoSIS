import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.model_registry.domain.status import ActivationAction, ModelStatus
from app.shared.database import Base, CreatedAtMixin, enum_check


class ModelVersionRecord(Base):
    """Versión inmutable de un modelo entrenado (sección 6.2 de la base).

    El modelo entrenado se guarda aquí mismo, serializado en `serialized_model`: el sistema
    no depende de archivos en disco.
    """

    __tablename__ = "model_versions"
    __table_args__ = (
        enum_check("status", ModelStatus, "status_allowed"),
        CheckConstraint("char_length(model_sha256) = 64", name="model_sha256_length"),
        CheckConstraint("training_row_count > 0", name="training_row_count_positive"),
        # Exactamente un modelo activo como máximo.
        Index(
            "uq_model_versions_single_active",
            text("(true)"),
            unique=True,
            postgresql_where=text(f"status = '{ModelStatus.ACTIVE}'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    version: Mapped[str] = mapped_column(String(20), unique=True)
    training_job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("training_jobs.id", ondelete="RESTRICT"), unique=True
    )
    # Cuántas filas se usaron y de dónde salieron (cargas CSV y predicciones con resultado real).
    training_row_count: Mapped[int] = mapped_column(Integer)
    data_summary: Mapped[dict[str, Any]] = mapped_column(JSONB)
    algorithm: Mapped[str] = mapped_column(String(100))
    hyperparameters: Mapped[dict[str, Any]] = mapped_column(JSONB)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB)
    acceptance_report: Mapped[dict[str, Any]] = mapped_column(JSONB)
    dependencies: Mapped[dict[str, str]] = mapped_column(JSONB)
    preprocessing_version: Mapped[str] = mapped_column(String(20))
    random_seed: Mapped[int] = mapped_column(Integer)
    # Pipeline de scikit-learn serializado con joblib. Diferido: solo se lee al cargar el modelo.
    serialized_model: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    model_sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), index=True)
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ModelActivationEventRecord(CreatedAtMixin, Base):
    """Auditoría de activaciones y rollbacks. Permite reconstruir qué modelo estuvo activo."""

    __tablename__ = "model_activation_events"
    __table_args__ = (enum_check("action", ActivationAction, "action_allowed"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("model_versions.id", ondelete="RESTRICT"), index=True
    )
    previous_model_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("model_versions.id", ondelete="RESTRICT")
    )
    action: Mapped[str] = mapped_column(String(20))
    performed_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )
