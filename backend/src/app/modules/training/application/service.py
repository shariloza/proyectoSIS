import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.datasets.application.training_data import TrainingDataService
from app.modules.model_registry.infrastructure.records import ModelVersionRecord
from app.modules.training.domain.job_status import ACTIVE_STATUSES
from app.modules.training.infrastructure.records import TrainingJobRecord
from app.shared.errors import ConflictError, NotFoundError

RECENT_JOBS_LIMIT = 20


class TrainingService:
    def __init__(self, session: Session) -> None:
        self._session = session

    def enqueue(self, requested_by: uuid.UUID) -> TrainingJobRecord:
        """Pide un entrenamiento con todos los datos de la base. Lo procesa el worker."""
        summary = TrainingDataService(self._session).summary()
        if summary.available_rows < summary.minimum_rows:
            raise ConflictError(
                f"Se necesitan al menos {summary.minimum_rows} filas para entrenar "
                f"(hay {summary.available_rows}). Sube un CSV primero.",
                details={"available_rows": summary.available_rows},
            )
        in_progress = self._session.scalar(
            select(TrainingJobRecord).where(TrainingJobRecord.status.in_(ACTIVE_STATUSES))
        )
        if in_progress is not None:
            raise ConflictError(
                "Ya hay un entrenamiento en curso.", details={"job_id": str(in_progress.id)}
            )
        job = TrainingJobRecord(requested_by=requested_by)
        self._session.add(job)
        self._session.flush()
        self._session.refresh(job)
        return job

    def get(self, job_id: uuid.UUID) -> tuple[TrainingJobRecord, ModelVersionRecord | None]:
        job = self._session.get(TrainingJobRecord, job_id)
        if job is None:
            raise NotFoundError("Trabajo de entrenamiento no encontrado.")
        return job, self._result_of(job.id)

    def recent(self) -> list[tuple[TrainingJobRecord, ModelVersionRecord | None]]:
        jobs = self._session.scalars(
            select(TrainingJobRecord)
            .order_by(TrainingJobRecord.created_at.desc())
            .limit(RECENT_JOBS_LIMIT)
        )
        return [(job, self._result_of(job.id)) for job in jobs]

    def _result_of(self, job_id: uuid.UUID) -> ModelVersionRecord | None:
        return self._session.scalar(
            select(ModelVersionRecord).where(ModelVersionRecord.training_job_id == job_id)
        )
