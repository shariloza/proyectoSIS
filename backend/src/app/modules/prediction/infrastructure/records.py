import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.prediction.domain.risk_band import RiskBand
from app.shared.database import Base, CreatedAtMixin, enum_check


class PredictionRecord(CreatedAtMixin, Base):
    """Historial de predicciones. Solo guarda las features del modelo, sin datos identificables."""

    __tablename__ = "predictions"
    __table_args__ = (
        enum_check("risk_band", RiskBand, "risk_band_allowed"),
        CheckConstraint("predicted_class IN (0, 1)", name="predicted_class_binary"),
        CheckConstraint("probability BETWEEN 0 AND 1", name="probability_range"),
        CheckConstraint("latency_milliseconds >= 0", name="latency_non_negative"),
        CheckConstraint("actual_class IN (0, 1)", name="actual_class_binary"),
        Index("ix_predictions_created_at", "created_at"),
        Index("ix_predictions_model_version_created_at", "model_version_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("model_versions.id", ondelete="RESTRICT")
    )
    input_features: Mapped[dict[str, Any]] = mapped_column(JSONB)
    predicted_class: Mapped[int] = mapped_column(SmallInteger)
    probability: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    risk_band: Mapped[str] = mapped_column(String(10))
    latency_milliseconds: Mapped[int] = mapped_column(Integer)
    # Resultado real (0/1) ingresado por una persona. Vacío hasta que alguien lo registre.
    # Las predicciones con resultado real también se usan para re-entrenar.
    actual_class: Mapped[int | None] = mapped_column(SmallInteger)
    actual_recorded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # NULL si lo ingresó la misma persona que pidió la predicción (sin cuenta).
    actual_recorded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )
