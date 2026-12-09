import uuid

import pytest
from fastapi.testclient import TestClient

from tests.api.conftest import VALID_PROFILE

pytestmark = pytest.mark.integration

URL = "/api/v1/predictions"


def test_prediction_uses_active_model_and_is_stored(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    response = client.post(URL, json=VALID_PROFILE)

    assert response.status_code == 201
    body = response.json()
    assert body["model_version"] == "v1"
    assert body["prediction"] in (0, 1)
    assert 0 <= body["probability"] <= 1
    assert body["risk_band"] in ("LOW", "MODERATE", "HIGH")
    assert "NO es un diagnóstico" in body["disclaimer"]

    history = client.get(URL, params={"size": 100}, headers=admin_headers).json()
    stored = next(item for item in history["items"] if item["id"] == body["id"])
    assert stored["input"] == VALID_PROFILE
    assert stored["model_version"] == "v1"
    assert stored["probability"] == body["probability"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("age", 17),
        ("academic_pressure", 6),
        ("grade_point_average", 10.5),
        ("sleep_duration", "Others"),
        ("gender", "Unknown"),
    ],
)
def test_out_of_range_input_is_rejected(client: TestClient, field: str, value: object) -> None:
    response = client.post(URL, json=VALID_PROFILE | {field: value})

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert any(detail["field"] == field for detail in error["details"])
    assert error["request_id"]


def test_sensitive_or_unknown_fields_are_rejected(client: TestClient) -> None:
    response = client.post(URL, json=VALID_PROFILE | {"suicidal_thoughts": "Yes"})

    assert response.status_code == 422


def test_history_requires_authentication(client: TestClient) -> None:
    response = client.get(URL)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


def test_history_rejects_forged_token(client: TestClient) -> None:
    forged = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIiwicm9sZSI6ImFkbWluIn0.c2lnbmF0dXJhLWZhbHNh"
    response = client.get(URL, headers={"Authorization": f"Bearer {forged}"})

    assert response.status_code == 401


def test_history_is_paginated(client: TestClient, admin_headers: dict[str, str]) -> None:
    for _ in range(3):
        client.post(URL, json=VALID_PROFILE)

    page = client.get(URL, params={"page": 1, "size": 2}, headers=admin_headers).json()

    assert page["size"] == 2
    assert len(page["items"]) == 2
    assert page["total"] >= 3
    dates = [item["created_at"] for item in page["items"]]
    assert dates == sorted(dates, reverse=True)


def test_actual_result_is_stored_next_to_the_ai_result(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    prediction = client.post(URL, json=VALID_PROFILE).json()

    response = client.put(f"{URL}/{prediction['id']}/actual-result", json={"actual_class": 1})

    assert response.status_code == 200
    assert response.json()["actual_class"] == 1
    assert response.json()["prediction"] == prediction["prediction"]
    history = client.get(URL, params={"size": 100}, headers=admin_headers).json()
    stored = next(item for item in history["items"] if item["id"] == prediction["id"])
    assert stored["actual_class"] == 1
    assert stored["actual_recorded_at"] is not None


def test_without_account_the_actual_result_can_be_set_only_once(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    prediction_id = client.post(URL, json=VALID_PROFILE).json()["id"]
    client.put(f"{URL}/{prediction_id}/actual-result", json={"actual_class": 0})

    again = client.put(f"{URL}/{prediction_id}/actual-result", json={"actual_class": 1})
    corrected = client.put(
        f"{URL}/{prediction_id}/actual-result", json={"actual_class": 1}, headers=admin_headers
    )

    assert again.status_code == 409
    assert corrected.status_code == 200
    assert corrected.json()["actual_class"] == 1


def test_labeled_predictions_count_as_training_data(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    before = client.get("/api/v1/datasets/summary", headers=admin_headers).json()
    prediction_id = client.post(URL, json=VALID_PROFILE).json()["id"]

    client.put(f"{URL}/{prediction_id}/actual-result", json={"actual_class": 0})

    after = client.get("/api/v1/datasets/summary", headers=admin_headers).json()
    assert after["labeled_predictions"] == before["labeled_predictions"] + 1


@pytest.mark.parametrize("body", [{"actual_class": 2}, {"actual_class": "sí"}, {}])
def test_actual_result_must_be_zero_or_one(client: TestClient, body: dict[str, object]) -> None:
    prediction_id = client.post(URL, json=VALID_PROFILE).json()["id"]

    response = client.put(f"{URL}/{prediction_id}/actual-result", json=body)

    assert response.status_code == 422


def test_actual_result_of_unknown_prediction(client: TestClient) -> None:
    response = client.put(f"{URL}/{uuid.uuid4()}/actual-result", json={"actual_class": 1})

    assert response.status_code == 404


def test_history_rejects_invalid_page_size(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    response = client.get(URL, params={"size": 1000}, headers=admin_headers)

    assert response.status_code == 422
