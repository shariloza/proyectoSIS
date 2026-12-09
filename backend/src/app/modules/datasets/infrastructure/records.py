import uuid
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Float,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database import Base, CreatedAtMixin


class DatasetUploadRecord(CreatedAtMixin, Base):
    """Una carga de CSV hecha desde la interfaz y qué pasó con cada una de sus filas.

    El archivo no se guarda: sus filas válidas y nuevas quedan en `training_rows`.
    """

    __tablename__ = "dataset_uploads"
    __table_args__ = (
        CheckConstraint(
            "rows_received = rows_loaded + rows_duplicated + rows_invalid",
            name="row_counts_add_up",
        ),
        CheckConstraint(
            "rows_loaded >= 0 AND rows_duplicated >= 0 AND rows_invalid >= 0",
            name="row_counts_non_negative",
        ),
        CheckConstraint("char_length(file_sha256) = 64", name="file_sha256_length"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    original_filename: Mapped[str] = mapped_column(String(255))
    file_sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    rows_received: Mapped[int] = mapped_column(Integer)
    rows_loaded: Mapped[int] = mapped_column(Integer)
    rows_duplicated: Mapped[int] = mapped_column(Integer)
    rows_invalid: Mapped[int] = mapped_column(Integer)
    # Lista de {"line": n, "reasons": [...]} para que el usuario pueda corregir su CSV.
    invalid_rows: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # Columnas del CSV que se ignoraron y no se guardaron (p. ej. pensamientos suicidas).
    ignored_columns: Mapped[list[str]] = mapped_column(JSONB)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT")
    )


class TrainingRowRecord(CreatedAtMixin, Base):
    """Un estudiante de los datos de entrenamiento: las 11 variables del modelo y su resultado.

    `row_hash` es la huella de las 11 variables + el resultado: dos filas iguales no pueden
    guardarse dos veces (así se detectan los duplicados).
    """

    __tablename__ = "training_rows"
    __table_args__ = (CheckConstraint("depression IN (0, 1)", name="depression_binary"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    upload_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dataset_uploads.id", ondelete="RESTRICT"), index=True
    )
    gender: Mapped[str] = mapped_column(String(10))
    age: Mapped[float | None] = mapped_column(Float)
    grade_point_average: Mapped[float | None] = mapped_column(Float)
    academic_pressure: Mapped[float | None] = mapped_column(Float)
    study_satisfaction: Mapped[float | None] = mapped_column(Float)
    work_study_hours: Mapped[float | None] = mapped_column(Float)
    # Los valores vacíos de las columnas numéricas se imputan con la mediana al entrenar.
    financial_stress: Mapped[float | None] = mapped_column(Float)
    sleep_duration: Mapped[str] = mapped_column(String(20))
    dietary_habits: Mapped[str] = mapped_column(String(10))
    education_level: Mapped[str] = mapped_column(String(15))
    family_history: Mapped[str] = mapped_column(String(3))
    depression: Mapped[int] = mapped_column(SmallInteger)
    row_hash: Mapped[str] = mapped_column(String(64), unique=True)
