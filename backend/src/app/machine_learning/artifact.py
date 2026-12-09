"""Serialización del modelo entrenado y sus metadatos (sección 6.2 de la base).

El modelo no se guarda en un archivo: se convierte a bytes y se guarda en la tabla
`model_versions` junto con su huella SHA-256 y las versiones de las librerías.
"""

import hashlib
import io
import platform
from datetime import UTC, datetime
from importlib.metadata import version
from typing import Any

import joblib
from sklearn.pipeline import Pipeline

from app.machine_learning.schema import FEATURE_COLUMNS, PREPROCESSING_VERSION
from app.machine_learning.training import RANDOM_SEED, TrainingResult

# Librerías cuya versión debe coincidir para cargar un modelo de forma segura.
PINNED_LIBRARIES = ("scikit-learn", "numpy", "pandas", "joblib")


class ArtifactError(RuntimeError):
    """El modelo guardado está alterado o es incompatible con el entorno actual."""


def runtime_dependencies() -> dict[str, str]:
    return {"python": platform.python_version()} | {
        library: version(library) for library in PINNED_LIBRARIES
    }


def serialize_model(model: Pipeline) -> bytes:
    buffer = io.BytesIO()
    joblib.dump(model, buffer)
    return buffer.getvalue()


def sha256_of(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def build_metadata(
    result: TrainingResult, *, version_name: str, data_summary: dict[str, Any], model_sha256: str
) -> dict[str, Any]:
    """Todo lo que se registra de una versión del modelo, salvo el modelo mismo."""
    return {
        "version": version_name,
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "status": "APPROVED" if result.acceptance["approved"] else "REJECTED",
        "algorithm": result.algorithm,
        "hyperparameters": result.hyperparameters,
        "random_seed": RANDOM_SEED,
        "preprocessing_version": PREPROCESSING_VERSION,
        "feature_columns": list(FEATURE_COLUMNS),
        "data": data_summary | {"split_sizes": result.split_sizes},
        "metrics": {"validation": result.validation_metrics, "test": result.test_metrics},
        "comparison": result.comparison,
        "acceptance": result.acceptance,
        "dependencies": runtime_dependencies(),
        "model_sha256": model_sha256,
    }


def load_model(content: bytes, expected_sha256: str, dependencies: dict[str, str]) -> Pipeline:
    """Reconstruye el modelo verificando integridad (huella) y compatibilidad de librerías."""
    if sha256_of(content) != expected_sha256:
        raise ArtifactError("la huella del modelo guardado no coincide: modelo alterado")

    current = runtime_dependencies()
    mismatched = [
        f"{library} {dependencies.get(library)} != {current[library]}"
        for library in PINNED_LIBRARIES
        if dependencies.get(library) != current[library]
    ]
    if mismatched:
        raise ArtifactError("modelo incompatible con el entorno: " + ", ".join(mismatched))

    model = joblib.load(io.BytesIO(content))
    if not isinstance(model, Pipeline):
        raise ArtifactError("el modelo guardado no es un Pipeline de scikit-learn")
    return model
