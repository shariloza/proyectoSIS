"""Script de entrenamiento: de los datos limpios a un modelo listo para registrar.

Pasos (CRISP-ML(Q)):
  1. Datos: filas válidas y sin duplicados. En el sistema vienen de la base de datos
     (cargas CSV + predicciones con resultado real); en la línea de comandos, de un CSV.
  2. Entrenamiento y comparación de 4 modelos con GridSearchCV (training.py).
  3. Evaluación con los criterios de aceptación C1 a C8, y C9 si ya hay un modelo activo
     (evaluation.py).
  4. Serialización del modelo ganador y sus metadatos (artifact.py).

Uso por línea de comandos, para experimentar (no guarda nada en la base):
    python -m app.machine_learning.train --dataset ../data/raw/student_depression_dataset.csv
"""

import argparse
import dataclasses
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from app.machine_learning.artifact import build_metadata, serialize_model, sha256_of
from app.machine_learning.dataset import prepare, read_csv
from app.machine_learning.evaluation import with_regression_check
from app.machine_learning.training import Candidate, train


@dataclass(frozen=True)
class TrainedModel:
    metadata: dict[str, Any]
    serialized_model: bytes


def train_model(
    features: pd.DataFrame,
    target: pd.Series,
    *,
    version_name: str,
    data_summary: dict[str, Any],
    active_roc_auc: float | None,
    candidates: list[Candidate] | None = None,
) -> TrainedModel:
    # Paso 2: entrenar y elegir el mejor modelo.
    result = train(features, target, candidates)

    # Paso 3: un re-entrenamiento además no puede empeorar al modelo activo (C9).
    if active_roc_auc is not None:
        acceptance = with_regression_check(
            result.acceptance, result.test_metrics["roc_auc"], active_roc_auc
        )
        result = dataclasses.replace(result, acceptance=acceptance)

    # Paso 4: el modelo se convierte a bytes para guardarlo en la base de datos.
    serialized_model = serialize_model(result.model)
    metadata = build_metadata(
        result,
        version_name=version_name,
        data_summary=data_summary,
        model_sha256=sha256_of(serialized_model),
    )
    return TrainedModel(metadata=metadata, serialized_model=serialized_model)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    arguments = parser.parse_args()

    # Paso 1: datos desde un CSV.
    prepared = prepare(read_csv(arguments.dataset))
    trained = train_model(
        prepared.features,
        prepared.target,
        version_name="experimento",
        data_summary=prepared.report,
        active_roc_auc=None,
    )

    metadata = trained.metadata
    summary = {key: metadata[key] for key in ("status", "algorithm", "hyperparameters", "data")} | {
        "comparison": metadata["comparison"],
        "test": {
            name: value
            for name, value in metadata["metrics"]["test"].items()
            if name != "roc_curve"
        },
        "acceptance": metadata["acceptance"],
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
