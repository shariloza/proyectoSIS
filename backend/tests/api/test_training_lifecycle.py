"""Ciclo completo: cargar datos → re-entrenar (worker real) → activar → rollback."""

import time
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sklearn.dummy import DummyClassifier
from sklearn.linear_model import LogisticRegression
from sqlalchemy import update

from app.api.dependencies import AppState
from app.machine_learning.training import Candidate, default_candidates
from app.modules.model_registry.infrastructure.records import ModelVersionRecord
from app.modules.training.application.worker import TrainingWorker
from tests.api.conftest import VALID_PROFILE, make_worker, to_csv, unused_rows
from tests.api.test_datasets import upload

pytestmark = pytest.mark.integration

JOBS = "/api/v1/training-jobs"


def load_new_rows(client: TestClient, headers: dict[str, str], start: int) -> None:
    response = upload(client, headers, to_csv(unused_rows(start=start, count=300)))
    assert response.status_code == 201, response.text


def test_retraining_uses_database_rows_and_is_not_activated(
    client: TestClient, admin_headers: dict[str, str], state: AppState
) -> None:
    load_new_rows(client, admin_headers, start=1000)
    available = client.get("/api/v1/datasets/summary", headers=admin_headers).json()

    created = client.post(JOBS, headers=admin_headers)
    assert created.status_code == 202
    assert created.json()["status"] == "PENDING"

    duplicate = client.post(JOBS, headers=admin_headers)
    assert duplicate.status_code == 409

    assert make_worker(state).run_once() is True

    job = client.get(f"{JOBS}/{created.json()['id']}", headers=admin_headers).json()
    assert job["status"] == "SUCCEEDED", job["error_message"]
    candidate = job["result_model"]
    assert candidate["status"] in ("APPROVED", "REJECTED")
    assert client.get("/api/v1/models/active").json()["version"] == "v1"

    detail = client.get(f"/api/v1/models/{candidate['id']}", headers=admin_headers).json()
    assert detail["acceptance"]["criteria"][-1]["code"] == "C9"
    # Las predicciones con resultado real repetidas se cuentan una sola vez.
    assert detail["training_row_count"] <= available["available_rows"]
    assert detail["data_summary"]["rows_from_uploads"] == available["uploaded_rows"]


def test_activation_and_rollback(
    client: TestClient, admin_headers: dict[str, str], state: AppState
) -> None:
    models = client.get("/api/v1/models", headers=admin_headers).json()
    candidate = next(m for m in models if m["version"] != "v1")
    # Se fuerza APPROVED para probar la activación independientemente de las métricas.
    with state.sessions.begin() as session:
        session.execute(
            update(ModelVersionRecord)
            .where(ModelVersionRecord.id == uuid.UUID(candidate["id"]))
            .values(status="APPROVED")
        )

    activated = client.post(f"/api/v1/models/{candidate['id']}/activate", headers=admin_headers)
    assert activated.status_code == 200
    assert client.get("/api/v1/models/active").json()["id"] == candidate["id"]
    prediction = client.post("/api/v1/predictions", json=VALID_PROFILE).json()
    assert prediction["model_version"] == candidate["version"]

    again = client.post(f"/api/v1/models/{candidate['id']}/activate", headers=admin_headers)
    assert again.status_code == 409

    rolled_back = client.post("/api/v1/models/rollback", headers=admin_headers)
    assert rolled_back.status_code == 200
    assert rolled_back.json()["version"] == "v1"
    statuses = {
        m["version"]: m["status"]
        for m in client.get("/api/v1/models", headers=admin_headers).json()
    }
    assert statuses["v1"] == "ACTIVE"
    assert statuses[candidate["version"]] == "RETIRED"


def test_rejected_model_cannot_be_activated(
    client: TestClient, admin_headers: dict[str, str], state: AppState
) -> None:
    models = client.get("/api/v1/models", headers=admin_headers).json()
    target = next(m for m in models if m["status"] != "ACTIVE")
    with state.sessions.begin() as session:
        session.execute(
            update(ModelVersionRecord)
            .where(ModelVersionRecord.id == uuid.UUID(target["id"]))
            .values(status="REJECTED")
        )

    response = client.post(f"/api/v1/models/{target['id']}/activate", headers=admin_headers)

    assert response.status_code == 409
    assert client.get("/api/v1/models/active").json()["version"] == "v1"


def test_failed_training_keeps_active_model(
    client: TestClient, admin_headers: dict[str, str], state: AppState
) -> None:
    # Un modelo con un hiperparámetro imposible hace fallar el entrenamiento.
    broken = Candidate("LogisticRegression", LogisticRegression(C=-1.0), {})
    job_id = client.post(JOBS, headers=admin_headers).json()["id"]

    TrainingWorker(state.sessions, 300, candidates=[default_candidates()[0], broken]).run_once()

    job = client.get(f"{JOBS}/{job_id}", headers=admin_headers).json()
    assert job["status"] == "FAILED"
    assert "ValueError" in job["error_message"]
    assert job["result_model"] is None
    assert client.get("/api/v1/models/active").json()["version"] == "v1"
    assert client.get("/api/v1/health/ready").status_code == 200


class SlowClassifier(DummyClassifier):  # type: ignore[misc]
    """Tarda mucho más que el límite del test, sin depender de la velocidad de la máquina."""

    def fit(self, X: Any, y: Any, sample_weight: Any = None) -> "SlowClassifier":  # noqa: N803
        time.sleep(30)
        super().fit(X, y, sample_weight)
        return self


def test_training_timeout_is_enforced(
    client: TestClient, admin_headers: dict[str, str], state: AppState
) -> None:
    job_id = client.post(JOBS, headers=admin_headers).json()["id"]
    slow = Candidate("SlowClassifier", SlowClassifier(strategy="prior"), {})

    started = time.monotonic()
    TrainingWorker(state.sessions, 1, candidates=[slow]).run_once()
    assert time.monotonic() - started < 20  # el worker corta el proceso, no espera a que termine

    job = client.get(f"{JOBS}/{job_id}", headers=admin_headers).json()
    assert job["status"] == "TIMED_OUT"
    assert client.get("/api/v1/models/active").json()["version"] == "v1"


def test_unknown_job(client: TestClient, admin_headers: dict[str, str]) -> None:
    assert client.get(f"{JOBS}/{uuid.uuid4()}", headers=admin_headers).status_code == 404


def test_admin_endpoints_require_token(client: TestClient) -> None:
    some_id = str(uuid.uuid4())
    for method, url in [
        ("get", "/api/v1/models"),
        ("get", f"/api/v1/models/{some_id}"),
        ("post", f"/api/v1/models/{some_id}/activate"),
        ("post", "/api/v1/models/rollback"),
        ("get", JOBS),
        ("post", JOBS),
        ("get", "/api/v1/datasets"),
    ]:
        assert getattr(client, method)(url).status_code == 401, url
