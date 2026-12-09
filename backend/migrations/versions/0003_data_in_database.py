"""Todo en la base de datos: filas de entrenamiento, modelos serializados y resultado real.

- `datasets` (ruta a un CSV en disco) se reemplaza por `dataset_uploads` (registro de cada
  carga con sus conteos) y `training_rows` (una fila por estudiante).
- `model_versions` guarda el modelo serializado y cuántas filas usó, en lugar de una ruta.
- `predictions` gana el resultado real ingresado por una persona.

Los modelos y datasets de la versión anterior vivían en disco y no se pueden migrar a la base.
Por eso esta migración exige una base sin modelos ni datos (`docker compose down -v`).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _require_empty(*tables: str) -> None:
    if context.is_offline_mode():  # `alembic upgrade --sql` solo genera el SQL, sin datos
        return
    connection = op.get_bind()
    with_data = [
        table
        for table in tables
        if connection.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar()  # noqa: S608 - nombres fijos
    ]
    if with_data:
        raise RuntimeError(
            "La migración 0003 necesita una base sin datos de entrenamiento ni modelos "
            f"(tienen filas: {', '.join(with_data)}). Reinicia la base con `docker compose down -v`."
        )


def upgrade() -> None:
    _require_empty("datasets", "training_jobs", "model_versions", "predictions")

    op.drop_index(op.f("ix_training_jobs_dataset_id"), table_name="training_jobs")
    op.drop_column("training_jobs", "dataset_id")

    op.drop_index(op.f("ix_model_versions_dataset_id"), table_name="model_versions")
    op.drop_column("model_versions", "dataset_id")
    op.drop_column("model_versions", "artifact_path")
    op.drop_constraint(
        op.f("ck_model_versions_artifact_sha256_length"), "model_versions", type_="check"
    )
    op.alter_column("model_versions", "artifact_sha256", new_column_name="model_sha256")
    op.create_check_constraint(
        op.f("ck_model_versions_model_sha256_length"),
        "model_versions",
        "char_length(model_sha256) = 64",
    )
    op.add_column("model_versions", sa.Column("serialized_model", sa.LargeBinary(), nullable=False))
    op.add_column("model_versions", sa.Column("training_row_count", sa.Integer(), nullable=False))
    op.add_column(
        "model_versions",
        sa.Column("data_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_model_versions_training_row_count_positive"),
        "model_versions",
        "training_row_count > 0",
    )
    op.alter_column("model_versions", "training_job_id", nullable=False)

    op.drop_table("datasets")
    op.create_table(
        "dataset_uploads",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("rows_received", sa.Integer(), nullable=False),
        sa.Column("rows_loaded", sa.Integer(), nullable=False),
        sa.Column("rows_duplicated", sa.Integer(), nullable=False),
        sa.Column("rows_invalid", sa.Integer(), nullable=False),
        sa.Column("invalid_rows", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("ignored_columns", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "rows_received = rows_loaded + rows_duplicated + rows_invalid",
            name=op.f("ck_dataset_uploads_row_counts_add_up"),
        ),
        sa.CheckConstraint(
            "rows_loaded >= 0 AND rows_duplicated >= 0 AND rows_invalid >= 0",
            name=op.f("ck_dataset_uploads_row_counts_non_negative"),
        ),
        sa.CheckConstraint(
            "char_length(file_sha256) = 64", name=op.f("ck_dataset_uploads_file_sha256_length")
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by"],
            ["admin_users.id"],
            name=op.f("fk_dataset_uploads_uploaded_by_admin_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset_uploads")),
    )
    op.create_table(
        "training_rows",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("upload_id", sa.Uuid(), nullable=False),
        sa.Column("gender", sa.String(length=10), nullable=False),
        sa.Column("age", sa.Float(), nullable=True),
        sa.Column("grade_point_average", sa.Float(), nullable=True),
        sa.Column("academic_pressure", sa.Float(), nullable=True),
        sa.Column("study_satisfaction", sa.Float(), nullable=True),
        sa.Column("work_study_hours", sa.Float(), nullable=True),
        sa.Column("financial_stress", sa.Float(), nullable=True),
        sa.Column("sleep_duration", sa.String(length=20), nullable=False),
        sa.Column("dietary_habits", sa.String(length=10), nullable=False),
        sa.Column("education_level", sa.String(length=15), nullable=False),
        sa.Column("family_history", sa.String(length=3), nullable=False),
        sa.Column("depression", sa.SmallInteger(), nullable=False),
        sa.Column("row_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("depression IN (0, 1)", name=op.f("ck_training_rows_depression_binary")),
        sa.ForeignKeyConstraint(
            ["upload_id"],
            ["dataset_uploads.id"],
            name=op.f("fk_training_rows_upload_id_dataset_uploads"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_training_rows")),
        sa.UniqueConstraint("row_hash", name=op.f("uq_training_rows_row_hash")),
    )
    op.create_index(
        op.f("ix_training_rows_upload_id"), "training_rows", ["upload_id"], unique=False
    )

    op.add_column("predictions", sa.Column("actual_class", sa.SmallInteger(), nullable=True))
    op.add_column(
        "predictions",
        sa.Column("actual_recorded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("predictions", sa.Column("actual_recorded_by", sa.Uuid(), nullable=True))
    op.create_check_constraint(
        op.f("ck_predictions_actual_class_binary"), "predictions", "actual_class IN (0, 1)"
    )
    op.create_foreign_key(
        op.f("fk_predictions_actual_recorded_by_admin_users"),
        "predictions",
        "admin_users",
        ["actual_recorded_by"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    _require_empty("dataset_uploads", "training_jobs", "model_versions", "predictions")

    op.drop_constraint(
        op.f("fk_predictions_actual_recorded_by_admin_users"), "predictions", type_="foreignkey"
    )
    op.drop_constraint(op.f("ck_predictions_actual_class_binary"), "predictions", type_="check")
    op.drop_column("predictions", "actual_recorded_by")
    op.drop_column("predictions", "actual_recorded_at")
    op.drop_column("predictions", "actual_class")

    op.drop_index(op.f("ix_training_rows_upload_id"), table_name="training_rows")
    op.drop_table("training_rows")
    op.drop_table("dataset_uploads")
    op.create_table(
        "datasets",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("storage_path", sa.String(length=512), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("validation_report", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("char_length(sha256) = 64", name=op.f("ck_datasets_sha256_length")),
        sa.CheckConstraint("row_count > 0", name=op.f("ck_datasets_row_count_positive")),
        sa.CheckConstraint("size_bytes > 0", name=op.f("ck_datasets_size_bytes_positive")),
        sa.ForeignKeyConstraint(
            ["uploaded_by"],
            ["admin_users.id"],
            name=op.f("fk_datasets_uploaded_by_admin_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_datasets")),
        sa.UniqueConstraint("sha256", name=op.f("uq_datasets_sha256")),
        sa.UniqueConstraint("storage_path", name=op.f("uq_datasets_storage_path")),
    )

    op.alter_column("model_versions", "training_job_id", nullable=True)
    op.drop_constraint(
        op.f("ck_model_versions_training_row_count_positive"), "model_versions", type_="check"
    )
    op.drop_column("model_versions", "data_summary")
    op.drop_column("model_versions", "training_row_count")
    op.drop_column("model_versions", "serialized_model")
    op.drop_constraint(
        op.f("ck_model_versions_model_sha256_length"), "model_versions", type_="check"
    )
    op.alter_column("model_versions", "model_sha256", new_column_name="artifact_sha256")
    op.create_check_constraint(
        op.f("ck_model_versions_artifact_sha256_length"),
        "model_versions",
        "char_length(artifact_sha256) = 64",
    )
    op.add_column(
        "model_versions", sa.Column("artifact_path", sa.String(length=512), nullable=False)
    )
    op.create_unique_constraint(
        op.f("uq_model_versions_artifact_path"), "model_versions", ["artifact_path"]
    )
    op.add_column("model_versions", sa.Column("dataset_id", sa.Uuid(), nullable=False))
    op.create_foreign_key(
        op.f("fk_model_versions_dataset_id_datasets"),
        "model_versions",
        "datasets",
        ["dataset_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        op.f("ix_model_versions_dataset_id"), "model_versions", ["dataset_id"], unique=False
    )

    op.add_column("training_jobs", sa.Column("dataset_id", sa.Uuid(), nullable=False))
    op.create_foreign_key(
        op.f("fk_training_jobs_dataset_id_datasets"),
        "training_jobs",
        "datasets",
        ["dataset_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        op.f("ix_training_jobs_dataset_id"), "training_jobs", ["dataset_id"], unique=False
    )
