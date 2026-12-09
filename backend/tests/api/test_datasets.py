"""Carga de CSV fila por fila: inválidas y duplicadas se cuentan, las nuevas se guardan."""

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select

from app.api.dependencies import AppState
from app.config import Settings
from app.modules.datasets.infrastructure.records import TrainingRowRecord
from tests.api.conftest import initial_rows, sample_csv_bytes, to_csv, unused_rows

pytestmark = pytest.mark.integration

URL = "/api/v1/datasets"


def upload(
    client: TestClient,
    headers: dict[str, str],
    content: bytes,
    name: str = "data.csv",
    content_type: str = "text/csv",
) -> Response:
    response: Response = client.post(
        URL, headers=headers, files={"file": (name, content, content_type)}
    )
    return response


def rows_in_database(state: AppState) -> int:
    with state.sessions() as session:
        return session.scalar(select(func.count()).select_from(TrainingRowRecord)) or 0


def test_professor_example_200_rows(
    client: TestClient, admin_headers: dict[str, str], state: AppState
) -> None:
    """200 filas: 120 nuevas, 30 duplicadas y 50 inválidas → la base crece en 120."""
    new = unused_rows(start=0, count=120)
    duplicated = initial_rows().head(30)
    invalid = unused_rows(start=120, count=50).assign(CGPA=0.0)
    before = rows_in_database(state)

    response = upload(client, admin_headers, to_csv(pd.concat([new, duplicated, invalid])))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["rows_received"] == 200
    assert body["rows_loaded"] == 120
    assert body["rows_duplicated"] == 30
    assert body["rows_invalid"] == 50
    assert body["message"] == (
        "Se enviaron 200 filas para carga: se cargaron 120 filas exitosamente, "
        "30 filas no fueron cargadas por duplicidad y 50 eran inválidas."
    )
    assert rows_in_database(state) == before + 120


def test_invalid_rows_report_line_and_reason(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    rows = unused_rows(start=200, count=5)
    rows.loc[2, "Age"] = 70

    body = upload(client, admin_headers, to_csv(rows)).json()

    assert body["rows_invalid"] == 1
    assert body["invalid_rows"] == [{"line": 4, "reasons": ["Age: fuera del rango 18 a 60"]}]


def test_rows_repeated_inside_the_same_file_count_as_duplicates(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    rows = unused_rows(start=300, count=10)

    body = upload(client, admin_headers, to_csv(pd.concat([rows, rows.head(4)]))).json()

    assert body["rows_loaded"] == 10
    assert body["rows_duplicated"] == 4


def test_same_file_twice_loads_nothing_the_second_time(
    client: TestClient, admin_headers: dict[str, str], state: AppState
) -> None:
    content = to_csv(unused_rows(start=400, count=60))
    first = upload(client, admin_headers, content).json()
    before = rows_in_database(state)

    second = upload(client, admin_headers, content, name="otra-vez.csv")

    assert second.status_code == 201
    assert first["rows_loaded"] == 60
    assert second.json()["rows_loaded"] == 0
    assert second.json()["rows_duplicated"] == 60
    assert rows_in_database(state) == before


def test_excluded_columns_are_ignored(client: TestClient, admin_headers: dict[str, str]) -> None:
    body = upload(client, admin_headers, to_csv(unused_rows(start=500, count=3))).json()

    assert "Have you ever had suicidal thoughts ?" in body["ignored_columns"]
    assert "City" in body["ignored_columns"]
    assert not hasattr(TrainingRowRecord, "suicidal_thoughts")


def test_uploads_are_listed_newest_first(client: TestClient, admin_headers: dict[str, str]) -> None:
    uploads = client.get(URL, headers=admin_headers).json()

    assert len(uploads) >= 2
    dates = [item["created_at"] for item in uploads]
    assert dates == sorted(dates, reverse=True)
    assert all(item["message"].startswith("Se enviaron") for item in uploads)


def test_summary_counts_rows_available_for_training(
    client: TestClient, admin_headers: dict[str, str], state: AppState
) -> None:
    summary = client.get(f"{URL}/summary", headers=admin_headers).json()

    assert summary["uploaded_rows"] == rows_in_database(state)
    assert summary["minimum_rows"] == 500
    assert summary["last_model_version"] is not None
    assert summary["new_rows_since_last_model"] > 0


def test_missing_columns_reject_the_whole_file(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    content = unused_rows(start=600, count=10).drop(columns=["CGPA"])

    response = upload(client, admin_headers, to_csv(content))

    assert response.status_code == 422
    assert any("CGPA" in problem for problem in response.json()["error"]["details"])


def test_non_csv_is_rejected(client: TestClient, admin_headers: dict[str, str]) -> None:
    response = upload(client, admin_headers, b"MZ\x90", "x.exe", "application/octet-stream")

    assert response.status_code == 415


def test_oversized_file_is_rejected(
    client: TestClient, admin_headers: dict[str, str], settings: Settings
) -> None:
    oversized = b"a" * (settings.max_upload_megabytes * 1024 * 1024 + 1)

    response = upload(client, admin_headers, oversized)

    assert response.status_code == 413


def test_unreadable_csv_is_rejected(client: TestClient, admin_headers: dict[str, str]) -> None:
    response = upload(client, admin_headers, b"\x00\xff\xfe garbage")

    assert response.status_code == 422


def test_upload_requires_admin(client: TestClient) -> None:
    response = upload(client, {}, sample_csv_bytes(10, seed=23))

    assert response.status_code == 401
    assert client.get(f"{URL}/summary").status_code == 401
