"""Sistema recién instalado: la base empieza vacía y el primer modelo sale de un CSV cargado."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import AppState
from app.main import create_app
from tests.api.conftest import (
    SAMPLE_ROWS,
    SAMPLE_SEED,
    VALID_PROFILE,
    login,
    make_worker,
    new_state,
    sample_csv_bytes,
    to_csv,
    unused_rows,
)
from tests.conftest import CreateDatabase

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def empty_state(create_database: CreateDatabase) -> AppState:
    return new_state(create_database)


@pytest.fixture(scope="module")
def empty_client(empty_state: AppState) -> Iterator[TestClient]:
    with TestClient(create_app(empty_state)) as test_client:
        yield test_client


def upload(client: TestClient, headers: dict[str, str], content: bytes) -> dict[str, object]:
    response = client.post(
        "/api/v1/datasets", headers=headers, files={"file": ("datos.csv", content, "text/csv")}
    )
    assert response.status_code == 201, response.text
    body: dict[str, object] = response.json()
    return body


def test_new_system_has_no_data_and_no_model(empty_client: TestClient) -> None:
    headers = login(empty_client)

    summary = empty_client.get("/api/v1/datasets/summary", headers=headers).json()
    prediction = empty_client.post("/api/v1/predictions", json=VALID_PROFILE)

    assert summary["available_rows"] == 0
    assert summary["last_model_version"] is None
    assert prediction.status_code == 503
    assert "cargar un CSV" in prediction.json()["error"]["message"]
    assert empty_client.get("/api/v1/models/active").status_code == 404
    assert empty_client.get("/api/v1/health/live").status_code == 200
    assert empty_client.get("/api/v1/health/ready").status_code == 503


def test_training_needs_enough_rows(empty_client: TestClient) -> None:
    headers = login(empty_client)
    upload(empty_client, headers, to_csv(unused_rows(start=5000, count=100)))

    response = empty_client.post("/api/v1/training-jobs", headers=headers)

    assert response.status_code == 409
    assert "al menos 500 filas" in response.json()["error"]["message"]


def test_first_csv_trains_v1_and_it_is_not_activated_alone(
    empty_client: TestClient, empty_state: AppState
) -> None:
    headers = login(empty_client)
    first = upload(empty_client, headers, sample_csv_bytes(SAMPLE_ROWS, SAMPLE_SEED))
    assert first["rows_loaded"] == SAMPLE_ROWS - int(str(first["rows_invalid"]))

    job = empty_client.post("/api/v1/training-jobs", headers=headers)
    assert job.status_code == 202
    assert make_worker(empty_state).run_once() is True

    result = empty_client.get(f"/api/v1/training-jobs/{job.json()['id']}", headers=headers).json()
    assert result["status"] == "SUCCEEDED", result["error_message"]
    assert result["result_model"]["version"] == "v1"
    assert result["result_model"]["status"] in ("APPROVED", "REJECTED")
    # Ni siquiera el primer modelo se activa solo: lo activa el administrador.
    assert empty_client.get("/api/v1/models/active").status_code == 404
