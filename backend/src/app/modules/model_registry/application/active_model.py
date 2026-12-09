"""Caché en memoria del modelo activo. Se recarga sola cuando cambia la versión activa."""

import uuid
from dataclasses import dataclass
from threading import Lock

from sklearn.pipeline import Pipeline

from app.machine_learning.artifact import ArtifactError, load_model
from app.modules.model_registry.infrastructure.records import ModelVersionRecord
from app.shared.errors import ServiceUnavailableError


@dataclass(frozen=True)
class LoadedModel:
    id: uuid.UUID
    version: str
    pipeline: Pipeline


class ActiveModelProvider:
    def __init__(self) -> None:
        self._loaded: LoadedModel | None = None
        self._lock = Lock()

    def get(self, active: ModelVersionRecord) -> LoadedModel:
        """Devuelve el modelo activo. Solo lo lee de la base cuando cambia de versión."""
        with self._lock:
            if self._loaded is None or self._loaded.id != active.id:
                try:
                    pipeline = load_model(
                        active.serialized_model, active.model_sha256, active.dependencies
                    )
                except ArtifactError as error:
                    raise ServiceUnavailableError(
                        "El modelo activo no pudo cargarse.", details=str(error)
                    ) from error
                self._loaded = LoadedModel(active.id, active.version, pipeline)
            return self._loaded
