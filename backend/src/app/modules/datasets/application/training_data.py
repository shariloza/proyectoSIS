"""Datos de entrenamiento: todo lo que hay en la base en el momento de entrenar.

Se juntan dos fuentes:
- las filas cargadas desde CSV (`training_rows`);
- las predicciones con resultado real **confirmado por un administrador** (`predictions` con
  `actual_recorded_by`). Lo que reporta el estudiante sin cuenta se guarda, pero no se usa para
  entrenar ni evaluar hasta que un administrador lo registre o lo confirme: así nadie puede
  meter resultados falsos en el modelo.

Si una predicción con resultado real es idéntica a una fila ya cargada, se cuenta una sola vez.
Cada entrenamiento guarda la huella (`data_fingerprint`) del conjunto exacto que usó.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.machine_learning.dataset import (
    ROW_COLUMNS,
    describe,
    row_hash,
    split_features_and_target,
)
from app.machine_learning.schema import NUMERIC_FEATURES, TARGET
from app.modules.datasets.infrastructure.records import TrainingRowRecord
from app.modules.model_registry.infrastructure.records import ModelVersionRecord
from app.modules.prediction.infrastructure.records import PredictionRecord

# Por debajo de esto la división 70/15/15 deja conjuntos demasiado chicos para evaluar.
MIN_TRAINING_ROWS = 500
# Resultado real registrado o confirmado por un administrador.
CONFIRMED = PredictionRecord.actual_recorded_by.is_not(None)


class NotEnoughTrainingDataError(ValueError):
    """No hay datos suficientes en la base para entrenar."""


@dataclass(frozen=True)
class TrainingData:
    features: pd.DataFrame
    target: pd.Series
    summary: dict[str, Any]


@dataclass(frozen=True)
class TrainingDataSummary:
    """Lo que la interfaz muestra antes de entrenar."""

    uploaded_rows: int
    labeled_predictions: int  # confirmadas por un administrador: las únicas que entrenan
    pending_confirmation: int  # reportadas por el estudiante, todavía sin confirmar
    minimum_rows: int
    last_model_version: str | None
    last_model_rows: int | None
    new_rows_since_last_model: int

    @property
    def available_rows(self) -> int:
        return self.uploaded_rows + self.labeled_predictions


class TrainingDataService:
    def __init__(self, session: Session) -> None:
        self._session = session

    def summary(self) -> TrainingDataSummary:
        last_model = self._session.scalar(
            select(ModelVersionRecord).order_by(ModelVersionRecord.trained_at.desc()).limit(1)
        )
        since = last_model.trained_at if last_model else None
        return TrainingDataSummary(
            uploaded_rows=self._count_uploaded_rows(),
            labeled_predictions=self._count_labeled_predictions(),
            pending_confirmation=self._count_pending_confirmation(),
            minimum_rows=MIN_TRAINING_ROWS,
            last_model_version=last_model.version if last_model else None,
            last_model_rows=last_model.training_row_count if last_model else None,
            new_rows_since_last_model=(
                self._count_uploaded_rows(since) + self._count_labeled_predictions(since)
            ),
        )

    def load(self) -> TrainingData:
        uploaded = self._uploaded_rows()
        labeled = self._labeled_predictions()
        combined = pd.concat([uploaded, labeled], ignore_index=True)
        unique = combined.drop_duplicates(ignore_index=True)

        if len(unique) < MIN_TRAINING_ROWS:
            raise NotEnoughTrainingDataError(
                f"Se necesitan al menos {MIN_TRAINING_ROWS} filas para entrenar "
                f"(hay {len(unique)}). Sube un CSV desde la pantalla de datos."
            )
        if unique[TARGET].nunique() < 2:
            raise NotEnoughTrainingDataError(
                "Los datos solo tienen un tipo de resultado: hacen falta casos con y sin depresión."
            )

        features, target = split_features_and_target(unique)
        labeled_kept = len(unique) - len(uploaded)
        summary = {
            "rows_from_uploads": len(uploaded),
            "rows_from_predictions": labeled_kept,
            "duplicates_removed": len(combined) - len(unique),
            "data_fingerprint": fingerprint(unique),
            **describe(features, target),
        }
        return TrainingData(features=features, target=target, summary=summary)

    def _uploaded_rows(self) -> pd.DataFrame:
        columns = [getattr(TrainingRowRecord, name) for name in ROW_COLUMNS]
        rows = self._session.execute(select(*columns).order_by(TrainingRowRecord.id)).all()
        return _as_frame([row._asdict() for row in rows])

    def _labeled_predictions(self) -> pd.DataFrame:
        rows = self._session.execute(
            select(PredictionRecord.input_features, PredictionRecord.actual_class)
            .where(PredictionRecord.actual_class.is_not(None), CONFIRMED)
            .order_by(PredictionRecord.created_at)
        ).all()
        return _as_frame([features | {TARGET: actual} for features, actual in rows])

    def _count_uploaded_rows(self, since: datetime | None = None) -> int:
        query = select(func.count()).select_from(TrainingRowRecord)
        if since is not None:
            query = query.where(TrainingRowRecord.created_at > since)
        return self._session.scalar(query) or 0

    def _count_labeled_predictions(self, since: datetime | None = None) -> int:
        query = select(func.count()).where(PredictionRecord.actual_class.is_not(None), CONFIRMED)
        if since is not None:
            query = query.where(PredictionRecord.actual_recorded_at > since)
        return self._session.scalar(query) or 0

    def _count_pending_confirmation(self) -> int:
        query = select(func.count()).where(
            PredictionRecord.actual_class.is_not(None),
            PredictionRecord.actual_recorded_by.is_(None),
        )
        return self._session.scalar(query) or 0


def fingerprint(rows: pd.DataFrame) -> str:
    """Huella SHA-256 del conjunto: no depende del orden de las filas, sí de cada valor y resultado.

    Permite comprobar después si dos modelos se entrenaron con exactamente los mismos datos.
    """
    hashes = sorted(row_hash(row) for row in rows.to_dict("records"))
    return hashlib.sha256("\n".join(hashes).encode()).hexdigest()


def _as_frame(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Mismas columnas y tipos para ambas fuentes, así los duplicados se reconocen bien."""
    frame = pd.DataFrame(rows, columns=list(ROW_COLUMNS))
    numeric = [feature.name for feature in NUMERIC_FEATURES]
    frame[numeric] = frame[numeric].astype(float)
    frame[TARGET] = frame[TARGET].astype(int)
    return frame
