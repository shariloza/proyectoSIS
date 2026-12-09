import time
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.machine_learning.evaluation import DECISION_THRESHOLD
from app.machine_learning.schema import FEATURE_COLUMNS
from app.modules.model_registry.application.active_model import ActiveModelProvider
from app.modules.model_registry.application.service import ModelRegistryService
from app.modules.model_registry.infrastructure.records import ModelVersionRecord
from app.modules.prediction.domain.risk_band import band_for
from app.modules.prediction.infrastructure.records import PredictionRecord
from app.shared.errors import ConflictError, NotFoundError, ServiceUnavailableError


class PredictionService:
    def __init__(self, session: Session, models: ActiveModelProvider) -> None:
        self._session = session
        self._models = models

    def predict(self, features: dict[str, Any]) -> tuple[PredictionRecord, str]:
        """Predice con el modelo ACTIVO y guarda la predicción en el historial."""
        active = ModelRegistryService(self._session).get_active()
        if active is None:
            raise ServiceUnavailableError(
                "Todavía no hay un modelo activo. Un administrador debe cargar un CSV, "
                "entrenar y activar el primer modelo."
            )
        model = self._models.get(active)

        start = time.perf_counter()
        row = pd.DataFrame([features], columns=list(FEATURE_COLUMNS))
        probability = float(model.pipeline.predict_proba(row)[0, 1])
        latency_milliseconds = round((time.perf_counter() - start) * 1000)

        record = PredictionRecord(
            model_version_id=model.id,
            input_features=features,
            predicted_class=int(probability >= DECISION_THRESHOLD),
            probability=Decimal(f"{probability:.4f}"),
            risk_band=band_for(probability),
            latency_milliseconds=latency_milliseconds,
        )
        self._session.add(record)
        self._session.flush()
        self._session.refresh(record)
        return record, model.version

    def record_actual_result(
        self, prediction_id: uuid.UUID, actual_class: int, recorded_by: uuid.UUID | None
    ) -> tuple[PredictionRecord, str]:
        """Guarda el resultado real (0/1) de una predicción.

        Quien pidió la predicción (sin cuenta) puede registrarlo una sola vez; un
        administrador (`recorded_by`) puede registrarlo o corregirlo cuando quiera.
        """
        row = self._session.execute(
            select(PredictionRecord, ModelVersionRecord.version)
            .join(ModelVersionRecord, PredictionRecord.model_version_id == ModelVersionRecord.id)
            .where(PredictionRecord.id == prediction_id)
            .with_for_update(of=PredictionRecord)
        ).one_or_none()
        if row is None:
            raise NotFoundError("Predicción no encontrada.")
        record, version = row
        if recorded_by is None and record.actual_class is not None:
            raise ConflictError(
                "El resultado real de esta predicción ya fue registrado. "
                "Solo un administrador puede corregirlo."
            )
        record.actual_class = actual_class
        record.actual_recorded_at = datetime.now(UTC)
        record.actual_recorded_by = recorded_by
        self._session.flush()
        return record, version

    def history(
        self, page: int, size: int, model_version_id: uuid.UUID | None
    ) -> tuple[list[tuple[PredictionRecord, str]], int]:
        query = select(PredictionRecord, ModelVersionRecord.version).join(
            ModelVersionRecord, PredictionRecord.model_version_id == ModelVersionRecord.id
        )
        if model_version_id is not None:
            query = query.where(PredictionRecord.model_version_id == model_version_id)

        total = self._session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = self._session.execute(
            query.order_by(PredictionRecord.created_at.desc(), PredictionRecord.id)
            .offset((page - 1) * size)
            .limit(size)
        ).all()
        return [(record, version) for record, version in rows], total
