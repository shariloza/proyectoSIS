"""Las migraciones crean el esquema aprobado y sus restricciones se cumplen en PostgreSQL."""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.shared.database import Base
from tests.integration.conftest import Migrate

pytestmark = pytest.mark.integration

EXPECTED_TABLES = {
    "admin_users",
    "dataset_uploads",
    "training_rows",
    "training_jobs",
    "model_versions",
    "model_activation_events",
    "predictions",
}


@pytest.fixture(scope="module", autouse=True)
def _schema(migrate: Migrate) -> None:
    migrate("upgrade", "head")


@pytest.fixture
def connection(engine: Engine) -> Iterator[Connection]:
    """Conexión cuya transacción se revierte al terminar cada test."""
    with engine.connect() as connection, connection.begin() as transaction:
        yield connection
        transaction.rollback()


def _insert(connection: Connection, table: str, **values: Any) -> uuid.UUID:
    columns = ", ".join(values)
    placeholders = ", ".join(f":{key}" for key in values)
    row = connection.execute(
        text(f"INSERT INTO {table} ({columns}) VALUES ({placeholders}) RETURNING id"), values
    )
    return uuid.UUID(str(row.scalar_one()))


def _admin(connection: Connection) -> uuid.UUID:
    return _insert(
        connection,
        "admin_users",
        email=f"{uuid.uuid4().hex[:8]}@test.local",
        password_hash="hash-de-prueba",  # noqa: S106 - no es una contraseña real
        role="admin",
    )


def _upload(connection: Connection, **counts: int) -> uuid.UUID:
    values = {"rows_received": 1, "rows_loaded": 1, "rows_duplicated": 0, "rows_invalid": 0}
    return _insert(
        connection,
        "dataset_uploads",
        original_filename="datos.csv",
        file_sha256="a" * 64,
        size_bytes=100,
        invalid_rows="[]",
        ignored_columns="[]",
        uploaded_by=_admin(connection),
        **(values | counts),
    )


def _training_row(connection: Connection, upload_id: uuid.UUID, row_hash: str) -> None:
    connection.execute(
        text(
            """
            INSERT INTO training_rows (upload_id, gender, age, grade_point_average,
                academic_pressure, study_satisfaction, work_study_hours, financial_stress,
                sleep_duration, dietary_habits, education_level, family_history, depression,
                row_hash)
            VALUES (:upload_id, 'Male', 21, 7.5, 3, 3, 6, 2, '5-6 hours', 'Healthy',
                'undergraduate', 'No', 1, :row_hash)
            """
        ),
        {"upload_id": upload_id, "row_hash": row_hash},
    )


def _job(connection: Connection) -> uuid.UUID:
    return _insert(connection, "training_jobs", requested_by=_admin(connection))


def _model(connection: Connection, status: str) -> uuid.UUID:
    return _insert(
        connection,
        "model_versions",
        version=f"v-{uuid.uuid4().hex[:8]}",
        training_job_id=_job(connection),
        training_row_count=10,
        data_summary="{}",
        algorithm="LogisticRegression",
        hyperparameters="{}",
        metrics="{}",
        acceptance_report="{}",
        dependencies="{}",
        preprocessing_version="1",
        random_seed=42,
        serialized_model=b"modelo",
        model_sha256="b" * 64,
        status=status,
        trained_at="2026-11-19T00:00:00Z",
    )


def _prediction(connection: Connection, model_id: uuid.UUID, **values: Any) -> uuid.UUID:
    defaults = {
        "input_features": "{}",
        "predicted_class": 1,
        "probability": 0.8,
        "risk_band": "HIGH",
        "latency_milliseconds": 3,
    }
    return _insert(connection, "predictions", model_version_id=model_id, **(defaults | values))


def test_creates_all_tables(engine: Engine) -> None:
    assert set(inspect(engine).get_table_names()) >= EXPECTED_TABLES


def test_migration_matches_records(connection: Connection) -> None:
    diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)

    assert diff == []


def test_only_one_model_can_be_active(connection: Connection) -> None:
    _model(connection, "ACTIVE")

    with pytest.raises(IntegrityError, match="uq_model_versions_single_active"):
        _model(connection, "ACTIVE")


def test_rejects_unknown_model_status(connection: Connection) -> None:
    with pytest.raises(IntegrityError, match="ck_model_versions_status_allowed"):
        _model(connection, "DEPLOYED")


def test_rejects_probability_out_of_range(connection: Connection) -> None:
    model_id = _model(connection, "ACTIVE")

    with pytest.raises(IntegrityError, match="ck_predictions_probability_range"):
        _prediction(connection, model_id, probability=1.5)


def test_actual_result_must_be_binary(connection: Connection) -> None:
    model_id = _model(connection, "ACTIVE")
    _prediction(connection, model_id, actual_class=None)
    _prediction(connection, model_id, actual_class=0)

    with pytest.raises(IntegrityError, match="ck_predictions_actual_class_binary"):
        _prediction(connection, model_id, actual_class=2)


def test_the_same_training_row_cannot_be_stored_twice(connection: Connection) -> None:
    upload_id = _upload(connection)
    _training_row(connection, upload_id, "c" * 64)

    with pytest.raises(IntegrityError, match="uq_training_rows_row_hash"):
        _training_row(connection, upload_id, "c" * 64)


def test_upload_counts_must_add_up(connection: Connection) -> None:
    with pytest.raises(IntegrityError, match="ck_dataset_uploads_row_counts_add_up"):
        _upload(connection, rows_received=200, rows_loaded=120, rows_duplicated=30)


def test_upload_with_rows_cannot_be_deleted(connection: Connection) -> None:
    upload_id = _upload(connection)
    _training_row(connection, upload_id, "d" * 64)

    with pytest.raises(IntegrityError, match="fk_training_rows_upload_id_dataset_uploads"):
        connection.execute(text("DELETE FROM dataset_uploads WHERE id = :id"), {"id": upload_id})


def test_downgrade_and_upgrade_roundtrip(engine: Engine, migrate: Migrate) -> None:
    migrate("downgrade", "base")
    assert not EXPECTED_TABLES & set(inspect(engine).get_table_names())

    migrate("upgrade", "head")
    assert set(inspect(engine).get_table_names()) >= EXPECTED_TABLES


def _old_model(connection: Connection) -> uuid.UUID:
    """Modelo con el esquema anterior a 0003 (dataset y artefacto en disco)."""
    dataset_id = _insert(
        connection,
        "datasets",
        original_filename="seed.csv",
        storage_path=f"datasets/{uuid.uuid4()}.csv",
        sha256="a" * 64,
        row_count=10,
        size_bytes=100,
        validation_report="{}",
    )
    return _insert(
        connection,
        "model_versions",
        version=f"v-{uuid.uuid4().hex[:8]}",
        dataset_id=dataset_id,
        algorithm="LogisticRegression",
        hyperparameters="{}",
        metrics="{}",
        acceptance_report="{}",
        dependencies="{}",
        preprocessing_version="1",
        random_seed=42,
        artifact_path=f"models/{uuid.uuid4()}.joblib",
        artifact_sha256="b" * 64,
        status="ACTIVE",
        trained_at="2026-11-19T00:00:00Z",
    )


def _clear_old_data(engine: Engine) -> None:
    with engine.begin() as connection:
        for table in ("predictions", "model_versions", "datasets"):
            connection.execute(text(f"DELETE FROM {table}"))


def test_clear_names_migration_keeps_saved_predictions(engine: Engine, migrate: Migrate) -> None:
    """0002 renombra latency_ms y la clave cgpa sin perder el historial existente."""
    migrate("downgrade", "0001")
    with engine.begin() as connection:
        _insert(
            connection,
            "predictions",
            model_version_id=_old_model(connection),
            input_features='{"cgpa": 7.5, "age": 21}',
            predicted_class=1,
            probability=0.8,
            risk_band="HIGH",
            latency_ms=4,
        )

    migrate("upgrade", "0002")

    with engine.begin() as connection:
        saved = connection.execute(
            text("SELECT input_features, latency_milliseconds FROM predictions")
        ).one()
    _clear_old_data(engine)
    migrate("upgrade", "head")
    assert saved.input_features == {"grade_point_average": 7.5, "age": 21}
    assert saved.latency_milliseconds == 4


def test_data_in_database_migration_requires_an_empty_database(
    engine: Engine, migrate: Migrate
) -> None:
    """Los modelos de antes vivían en disco: 0003 no los pierde en silencio, se detiene."""
    migrate("downgrade", "0002")
    with engine.begin() as connection:
        _old_model(connection)

    with pytest.raises(RuntimeError, match="docker compose down -v"):
        migrate("upgrade", "head")

    _clear_old_data(engine)
    migrate("upgrade", "head")
    assert "training_rows" in inspect(engine).get_table_names()
