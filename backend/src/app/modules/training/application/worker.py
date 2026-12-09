"""Procesa los trabajos de entrenamiento de la cola (tabla training_jobs).

1. Toma el trabajo pendiente más antiguo.
2. Lee de la base todos los datos de entrenamiento (cargas CSV + predicciones con resultado real).
3. Entrena en un proceso hijo con tiempo máximo: si se cuelga o falla, el trabajo queda en
   TIMED_OUT/FAILED con su error y el modelo activo no se toca.
4. Guarda la versión nueva (con el modelo serializado) en la base. Nunca se activa sola.
"""

import logging
import multiprocessing
import queue
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.machine_learning.train import TrainedModel, train_model
from app.machine_learning.training import Candidate
from app.modules.datasets.application.training_data import (
    NotEnoughTrainingDataError,
    TrainingData,
    TrainingDataService,
)
from app.modules.model_registry.application.service import ModelRegistryService
from app.modules.training.domain.job_status import JobStatus
from app.modules.training.infrastructure.records import TrainingJobRecord

logger = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 5
MAX_ERROR_LENGTH = 2000


def _train_in_child_process(
    data: TrainingData,
    version: str,
    active_roc_auc: float | None,
    candidates: list[Candidate] | None,
    outcome: "multiprocessing.Queue[tuple[str, Any]]",
) -> None:
    """Se ejecuta en un proceso aparte. Devuelve el modelo o el error por la cola `outcome`."""
    try:
        trained = train_model(
            data.features,
            data.target,
            version_name=version,
            data_summary=data.summary,
            active_roc_auc=active_roc_auc,
            candidates=candidates,
        )
    except Exception as error:
        outcome.put(("error", f"{type(error).__name__}: {error}"[:MAX_ERROR_LENGTH]))
        raise SystemExit(1) from None
    outcome.put(("ok", trained))


class TrainingWorker:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        timeout_seconds: int,
        candidates: list[Candidate] | None = None,
    ) -> None:
        self._sessions = sessions
        self._timeout = timeout_seconds
        # Solo los tests cambian los candidatos, para entrenar más rápido.
        self._candidates = candidates

    def run_forever(
        self, poll_seconds: float, should_stop: Callable[[], bool], heartbeat_file: Path
    ) -> None:
        """Bucle principal. Toca `heartbeat_file` en cada vuelta (lo usa el healthcheck)."""
        logger.info("worker iniciado", extra={"timeout_seconds": self._timeout})
        while not should_stop():
            heartbeat_file.touch()
            if not self.run_once():
                time.sleep(poll_seconds)

    def run_once(self) -> bool:
        """Procesa como máximo un trabajo. Devuelve True si procesó alguno."""
        self.expire_stale_jobs()
        job_id = self._claim()
        if job_id is None:
            return False
        self._process(job_id)
        return True

    def expire_stale_jobs(self) -> None:
        """Un RUNNING sin heartbeat reciente quedó huérfano (p. ej. el worker se reinició)."""
        limit = datetime.now(UTC) - timedelta(seconds=self._timeout + 4 * HEARTBEAT_SECONDS)
        with self._sessions.begin() as session:
            session.execute(
                update(TrainingJobRecord)
                .where(
                    TrainingJobRecord.status == JobStatus.RUNNING,
                    TrainingJobRecord.heartbeat_at < limit,
                )
                .values(
                    status=JobStatus.TIMED_OUT,
                    finished_at=datetime.now(UTC),
                    error_message="El trabajo quedó huérfano: sin heartbeat del worker.",
                )
            )

    def _claim(self) -> uuid.UUID | None:
        with self._sessions.begin() as session:
            job = session.scalar(
                select(TrainingJobRecord)
                .where(TrainingJobRecord.status == JobStatus.PENDING)
                .order_by(TrainingJobRecord.created_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if job is None:
                return None
            now = datetime.now(UTC)
            job.status = JobStatus.RUNNING
            job.started_at = job.heartbeat_at = now
            job.attempts += 1
            return job.id

    def _process(self, job_id: uuid.UUID) -> None:
        try:
            with self._sessions() as session:
                registry = ModelRegistryService(session)
                version = registry.next_version_name()
                active = registry.get_active()
                active_roc_auc = active.metrics["test"]["roc_auc"] if active else None
                data = TrainingDataService(session).load()
        except NotEnoughTrainingDataError as error:
            self._finish(job_id, JobStatus.FAILED, str(error))
            return
        logger.info(
            "entrenamiento iniciado",
            extra={"job_id": str(job_id), "version": version, "rows": len(data.features)},
        )

        outcome = self._run_with_timeout(job_id, data, version, active_roc_auc)
        if not isinstance(outcome, TrainedModel):
            status, message = outcome
            self._finish(job_id, status, message)
            logger.warning(
                "entrenamiento sin éxito", extra={"job_id": str(job_id), "status": status}
            )
            return

        try:
            with self._sessions.begin() as session:
                ModelRegistryService(session).register(
                    outcome.metadata, outcome.serialized_model, training_job_id=job_id
                )
                self._mark(session, job_id, JobStatus.SUCCEEDED, None)
        except Exception:
            logger.exception("no se pudo registrar el modelo", extra={"job_id": str(job_id)})
            self._finish(job_id, JobStatus.FAILED, "No se pudo registrar la versión del modelo.")
            return
        logger.info(
            "entrenamiento terminado",
            extra={
                "job_id": str(job_id),
                "version": version,
                "status": outcome.metadata["status"],
            },
        )

    def _run_with_timeout(
        self, job_id: uuid.UUID, data: TrainingData, version: str, active_roc_auc: float | None
    ) -> TrainedModel | tuple[JobStatus, str]:
        """Entrena en un proceso hijo. Devuelve el modelo, o (estado, mensaje) si no hubo éxito."""
        context = multiprocessing.get_context("spawn")
        outcome: multiprocessing.Queue[tuple[str, Any]] = context.Queue()
        process = context.Process(
            target=_train_in_child_process,
            args=(data, version, active_roc_auc, self._candidates, outcome),
            daemon=True,
        )
        process.start()
        deadline = time.monotonic() + self._timeout
        result: tuple[str, Any] | None = None
        # El resultado se lee de la cola mientras el hijo sigue vivo: si se esperara a que
        # termine primero, un modelo grande dejaría al hijo bloqueado escribiendo en la cola.
        while result is None and (remaining := deadline - time.monotonic()) > 0:
            try:
                result = outcome.get(timeout=min(HEARTBEAT_SECONDS, remaining))
            except queue.Empty:
                if not process.is_alive():
                    break
            self._heartbeat(job_id)

        if result is None and process.is_alive():
            process.terminate()
            process.join()
            return JobStatus.TIMED_OUT, f"Se superó el tiempo máximo de {self._timeout} s."
        process.join()
        if result is None:
            return (
                JobStatus.FAILED,
                f"El proceso de entrenamiento terminó con código {process.exitcode}.",
            )
        kind, payload = result
        if kind == "error":
            return JobStatus.FAILED, str(payload)
        trained: TrainedModel = payload
        return trained

    def _heartbeat(self, job_id: uuid.UUID) -> None:
        with self._sessions.begin() as session:
            session.execute(
                update(TrainingJobRecord)
                .where(TrainingJobRecord.id == job_id)
                .values(heartbeat_at=datetime.now(UTC))
            )

    def _finish(self, job_id: uuid.UUID, status: JobStatus, message: str | None) -> None:
        with self._sessions.begin() as session:
            self._mark(session, job_id, status, message)

    @staticmethod
    def _mark(session: Session, job_id: uuid.UUID, status: JobStatus, message: str | None) -> None:
        session.execute(
            update(TrainingJobRecord)
            .where(TrainingJobRecord.id == job_id)
            .values(status=status, error_message=message, finished_at=datetime.now(UTC))
        )
