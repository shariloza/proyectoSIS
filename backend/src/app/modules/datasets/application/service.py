"""Carga de CSV desde la interfaz, revisando fila por fila.

Cada fila termina en uno de tres grupos:
- inválida: no se guarda, pero se cuenta y se informa la línea y el motivo;
- duplicada: ya está en la base (o se repite dentro del mismo archivo); no se guarda;
- nueva: se guarda en `training_rows`.

El archivo en sí no se guarda. Todo ocurre en una sola transacción: si algo falla, no queda
nada a medias y los conteos siempre coinciden con lo que hay en la base.
"""

import hashlib
import io
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.machine_learning.dataset import (
    CheckedRows,
    DatasetValidationError,
    check_rows,
    read_csv,
    row_hash,
)
from app.modules.datasets.infrastructure.records import DatasetUploadRecord, TrainingRowRecord
from app.shared.errors import (
    InvalidInputError,
    NotFoundError,
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
)

ALLOWED_CONTENT_TYPES = frozenset({"text/csv", "application/vnd.ms-excel", "application/csv"})
# Se guarda el detalle de las primeras filas inválidas; el conteo siempre es el total.
MAX_INVALID_ROWS_REPORTED = 500


class DatasetService:
    def __init__(self, session: Session, max_bytes: int) -> None:
        self._session = session
        self._max_bytes = max_bytes

    @property
    def max_bytes(self) -> int:
        return self._max_bytes

    def upload(
        self,
        filename: str,
        content_type: str | None,
        content: bytes,
        uploaded_by: uuid.UUID,
    ) -> DatasetUploadRecord:
        if not filename.lower().endswith(".csv") or content_type not in ALLOWED_CONTENT_TYPES:
            raise UnsupportedMediaTypeError("Solo se aceptan archivos .csv (text/csv).")
        if len(content) > self._max_bytes:
            raise PayloadTooLargeError(
                f"El archivo supera el máximo de {self._max_bytes // (1024 * 1024)} MB."
            )

        try:
            checked = check_rows(read_csv(io.BytesIO(content)))
        except DatasetValidationError as error:
            raise InvalidInputError("El archivo no se puede cargar.", error.problems) from None

        upload = DatasetUploadRecord(
            original_filename=Path(filename).name[:255],
            file_sha256=hashlib.sha256(content).hexdigest(),
            size_bytes=len(content),
            rows_received=checked.received,
            rows_loaded=0,
            rows_duplicated=len(checked.valid),
            rows_invalid=len(checked.invalid),
            invalid_rows=[
                {"line": row.line, "reasons": row.reasons}
                for row in checked.invalid[:MAX_INVALID_ROWS_REPORTED]
            ],
            ignored_columns=checked.ignored_columns,
            uploaded_by=uploaded_by,
        )
        self._session.add(upload)
        self._session.flush()

        loaded = self._store_new_rows(upload.id, checked)
        upload.rows_loaded = loaded
        upload.rows_duplicated = len(checked.valid) - loaded
        self._session.flush()
        return upload

    def _store_new_rows(self, upload_id: uuid.UUID, checked: CheckedRows) -> int:
        """Inserta las filas válidas; las que ya existen (misma huella) se saltan solas."""
        if checked.valid.empty:
            return 0
        values = checked.valid.astype(object).where(checked.valid.notna(), None)
        rows = [
            {str(column): value for column, value in row.items()}
            | {"row_hash": row_hash(row), "upload_id": upload_id}
            for row in values.to_dict("records")
        ]
        inserted = self._session.scalars(
            insert(TrainingRowRecord)
            .on_conflict_do_nothing(index_elements=[TrainingRowRecord.row_hash])
            .returning(TrainingRowRecord.id),
            rows,
        ).all()
        return len(inserted)

    def list(self) -> list[DatasetUploadRecord]:
        return list(
            self._session.scalars(
                select(DatasetUploadRecord).order_by(DatasetUploadRecord.created_at.desc())
            )
        )

    def get(self, upload_id: uuid.UUID) -> DatasetUploadRecord:
        record = self._session.get(DatasetUploadRecord, upload_id)
        if record is None:
            raise NotFoundError("Carga no encontrada.")
        return record


def upload_message(upload: DatasetUploadRecord) -> str:
    """Mensaje para la interfaz, con la redacción pedida en las correcciones del proyecto."""
    return (
        f"Se enviaron {upload.rows_received} filas para carga: "
        f"se cargaron {upload.rows_loaded} filas exitosamente, "
        f"{upload.rows_duplicated} filas no fueron cargadas por duplicidad "
        f"y {upload.rows_invalid} eran inválidas."
    )
