import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile, status
from pydantic import BaseModel, Field

from app.api.dependencies import Admin, dataset_service, training_data_service
from app.api.errors import documented_errors
from app.modules.datasets.application.service import DatasetService, upload_message
from app.modules.datasets.application.training_data import TrainingDataService
from app.modules.datasets.infrastructure.records import DatasetUploadRecord

router = APIRouter(prefix="/datasets", tags=["Datos de entrenamiento"])


class InvalidRowOut(BaseModel):
    line: int = Field(description="Línea del archivo (la cabecera es la línea 1)")
    reasons: list[str]


class DatasetUploadOut(BaseModel):
    id: uuid.UUID
    original_filename: str
    rows_received: int = Field(description="Filas que traía el archivo")
    rows_loaded: int = Field(description="Filas nuevas guardadas en la base")
    rows_duplicated: int = Field(description="Filas que ya estaban en la base o repetidas")
    rows_invalid: int = Field(description="Filas con datos fuera de rango o mal escritos")
    message: str = Field(description="Resumen listo para mostrar al usuario")
    invalid_rows: list[InvalidRowOut] = Field(
        description="Detalle de las primeras 500 filas inválidas"
    )
    ignored_columns: list[str] = Field(
        description="Columnas del archivo que se ignoraron y no se guardaron"
    )
    created_at: datetime

    @classmethod
    def of(cls, record: DatasetUploadRecord) -> "DatasetUploadOut":
        return cls(
            id=record.id,
            original_filename=record.original_filename,
            rows_received=record.rows_received,
            rows_loaded=record.rows_loaded,
            rows_duplicated=record.rows_duplicated,
            rows_invalid=record.rows_invalid,
            message=upload_message(record),
            invalid_rows=[InvalidRowOut(**row) for row in record.invalid_rows],
            ignored_columns=record.ignored_columns,
            created_at=record.created_at,
        )


class TrainingDataSummaryOut(BaseModel):
    uploaded_rows: int = Field(description="Filas cargadas desde CSV")
    labeled_predictions: int = Field(
        description="Predicciones con resultado real confirmado por un administrador (entrenan)"
    )
    pending_confirmation: int = Field(
        description="Resultados reales reportados por estudiantes, aún sin confirmar (no entrenan)"
    )
    available_rows: int = Field(description="Total disponible para entrenar")
    minimum_rows: int = Field(description="Mínimo de filas para poder entrenar")
    last_model_version: str | None
    last_model_rows: int | None = Field(description="Filas que usó el último modelo entrenado")
    new_rows_since_last_model: int


Service = Annotated[DatasetService, Depends(dataset_service)]
TrainingData = Annotated[TrainingDataService, Depends(training_data_service)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Cargar un CSV de entrenamiento (admin)",
    description=(
        "Revisa el archivo **fila por fila**. Las filas inválidas y las duplicadas (ya "
        "presentes en la base) no se guardan, pero se cuentan. Las nuevas se guardan en la "
        "tabla `training_rows`. El archivo no se guarda. Solo se rechaza entero si no es un "
        "CSV legible o le faltan columnas. Las columnas excluidas del modelo se ignoran."
    ),
    response_model=DatasetUploadOut,
    responses=documented_errors(401, 403, 413, 415, 422),
)
def upload(
    admin: Admin, service: Service, file: Annotated[UploadFile, File(description="Archivo .csv")]
) -> DatasetUploadOut:
    # Función normal (no async): FastAPI la corre en un hilo aparte, así la revisión y el guardado
    # de miles de filas no bloquean al resto de la API (predicciones, health) mientras dura.
    # Se lee como máximo el límite + 1 byte: basta para detectar el exceso sin cargarlo entero.
    content = file.file.read(service.max_bytes + 1)
    record = service.upload(file.filename or "", file.content_type, content, admin.id)
    return DatasetUploadOut.of(record)


@router.get(
    "",
    summary="Historial de cargas (admin)",
    response_model=list[DatasetUploadOut],
    responses=documented_errors(401, 403),
)
def list_uploads(_: Admin, service: Service) -> list[DatasetUploadOut]:
    return [DatasetUploadOut.of(record) for record in service.list()]


@router.get(
    "/summary",
    summary="Datos disponibles para entrenar (admin)",
    description="Cuántas filas hay en la base y cuántas son nuevas desde el último modelo.",
    response_model=TrainingDataSummaryOut,
    responses=documented_errors(401, 403),
)
def summary(_: Admin, training_data: TrainingData) -> TrainingDataSummaryOut:
    result = training_data.summary()
    return TrainingDataSummaryOut(
        uploaded_rows=result.uploaded_rows,
        labeled_predictions=result.labeled_predictions,
        pending_confirmation=result.pending_confirmation,
        available_rows=result.available_rows,
        minimum_rows=result.minimum_rows,
        last_model_version=result.last_model_version,
        last_model_rows=result.last_model_rows,
        new_rows_since_last_model=result.new_rows_since_last_model,
    )
