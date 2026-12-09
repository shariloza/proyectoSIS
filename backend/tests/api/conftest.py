"""App real contra su propia base PostgreSQL temporal.

El modelo v1 se crea con el mismo camino que usa el sistema: se carga un CSV, se pide un
entrenamiento, el worker lo procesa y el administrador lo activa.
"""

from collections.abc import Iterator
from functools import lru_cache
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sklearn.linear_model import LogisticRegression
from sqlalchemy import select, update

from app.api.dependencies import AppState
from app.config import Settings, get_settings
from app.machine_learning.dataset import check_rows
from app.machine_learning.training import Candidate, default_candidates
from app.main import build_state, create_app
from app.modules.auth.application.service import AuthService
from app.modules.auth.infrastructure.records import AdminUserRecord
from app.modules.datasets.application.service import DatasetService
from app.modules.model_registry.application.service import ModelRegistryService
from app.modules.model_registry.infrastructure.records import ModelVersionRecord
from app.modules.training.application.service import TrainingService
from app.modules.training.application.worker import TrainingWorker
from app.shared.rate_limit import RateLimiter
from tests.conftest import CreateDatabase, run_migrations
from tests.machine_learning.conftest import DATASET_PATH

ADMIN_EMAIL = "admin@test.local"
ADMIN_PASSWORD = "test-admin-password"
SAMPLE_ROWS = 1500
SAMPLE_SEED = 11
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

VALID_PROFILE: dict[str, Any] = {
    "gender": "Female",
    "age": 21,
    "grade_point_average": 7.5,
    "academic_pressure": 4,
    "study_satisfaction": 2,
    "work_study_hours": 9,
    "financial_stress": 4,
    "sleep_duration": "5-6 hours",
    "dietary_habits": "Moderate",
    "education_level": "undergraduate",
    "family_history": "No",
}


@lru_cache(maxsize=1)
def full_dataset() -> pd.DataFrame:
    return pd.read_csv(DATASET_PATH)


def to_csv(rows: pd.DataFrame) -> bytes:
    return rows.to_csv(index=False).encode()


def sample_csv_bytes(rows: int, seed: int) -> bytes:
    """Muestra real del dataset. Mismo `seed` = mismas filas (útil para probar duplicados)."""
    return to_csv(full_dataset().sample(n=rows, random_state=seed))


def _only_valid(rows: pd.DataFrame) -> pd.DataFrame:
    rows = rows.reset_index(drop=True)
    invalid_positions = {row.line - 2 for row in check_rows(rows).invalid}
    return rows.drop(index=list(invalid_positions)).reset_index(drop=True)


def initial_rows() -> pd.DataFrame:
    """Filas válidas de la carga inicial: ya están en la base, así que son duplicadas."""
    return _only_valid(full_dataset().sample(n=SAMPLE_ROWS, random_state=SAMPLE_SEED))


def unused_rows(start: int, count: int) -> pd.DataFrame:
    """Filas válidas que todavía no están en la base. Cada test usa un tramo distinto."""
    dataset = full_dataset()
    initial_ids = dataset.sample(n=SAMPLE_ROWS, random_state=SAMPLE_SEED)["id"]
    pool = _only_valid(dataset[~dataset["id"].isin(initial_ids)])
    return pool.iloc[start : start + count].reset_index(drop=True)


def fast_candidates() -> list[Candidate]:
    return [
        default_candidates()[0],
        Candidate("LogisticRegression", LogisticRegression(max_iter=1000), {}),
    ]


def make_worker(state: AppState, timeout_seconds: int = 300) -> TrainingWorker:
    return TrainingWorker(state.sessions, timeout_seconds, candidates=fast_candidates())


def new_state(create_database: CreateDatabase) -> AppState:
    """Base recién migrada, solo con el administrador: como el sistema recién instalado."""
    engine = create_database()
    run_migrations(engine, "upgrade", "head")
    settings: Settings = get_settings().model_copy(
        update={
            "postgres_db": engine.url.database,
            "admin_email": ADMIN_EMAIL,
            "cors_origins": ["http://localhost:5173"],
        }
    )
    state = build_state(settings)
    state.prediction_limiter = RateLimiter(max_requests=10_000, window_seconds=60)
    state.login_limiter = RateLimiter(max_requests=10_000, window_seconds=60)
    with state.sessions.begin() as session:
        AuthService(session, state.hasher, state.tokens).ensure_admin(ADMIN_EMAIL, ADMIN_PASSWORD)
    return state


def admin_id(state: AppState) -> Any:
    with state.sessions() as session:
        return session.scalars(select(AdminUserRecord.id)).one()


def train_and_activate_first_model(state: AppState) -> None:
    """Carga un CSV, entrena con el worker real y activa el resultado como v1."""
    admin = admin_id(state)
    with state.sessions.begin() as session:
        DatasetService(session, MAX_UPLOAD_BYTES).upload(
            "inicial.csv", "text/csv", sample_csv_bytes(SAMPLE_ROWS, SAMPLE_SEED), admin
        )
        TrainingService(session).enqueue(admin)
    assert make_worker(state).run_once() is True
    with state.sessions.begin() as session:
        # Se fuerza APPROVED: con pocos datos el modelo rápido podría no cumplir los criterios.
        session.execute(update(ModelVersionRecord).values(status="APPROVED"))
        model = session.scalars(select(ModelVersionRecord)).one()
        ModelRegistryService(session).activate(model.id, performed_by=admin)


@pytest.fixture(scope="session")
def state(create_database: CreateDatabase) -> AppState:
    state = new_state(create_database)
    train_and_activate_first_model(state)
    return state


@pytest.fixture(scope="session")
def settings(state: AppState) -> Settings:
    return state.settings


@pytest.fixture(scope="session")
def client(state: AppState) -> Iterator[TestClient]:
    with TestClient(create_app(state)) as test_client:
        yield test_client


def login(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture(scope="session")
def admin_headers(client: TestClient) -> dict[str, str]:
    return login(client)
