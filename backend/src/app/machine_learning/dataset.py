"""Revisión fila por fila de un CSV de entrenamiento (CRISP-ML(Q): preparación de datos).

1. `read_csv` lee el archivo. El archivo entero solo se rechaza si no es un CSV legible,
   no tiene filas o le faltan columnas.
2. `check_rows` revisa cada fila: la deja como válida o la marca como inválida con su motivo
   (valor fuera de rango, categoría no permitida, número mal escrito...).
3. `row_hash` calcula la huella de una fila válida: dos filas con la misma huella son duplicadas.
4. `prepare` junta todo para entrenar desde un CSV (script de línea de comandos y tests).

Las columnas excluidas (pensamientos suicidas, ciudad, etc.) se ignoran y nunca se guardan.
"""

import csv
import hashlib
import io
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

import pandas as pd

from app.machine_learning.schema import (
    CATEGORICAL_FEATURES,
    EDUCATION_LEVEL_BY_DEGREE,
    EXCLUDED_COLUMNS,
    FEATURE_COLUMNS,
    NUMERIC_FEATURES,
    RAW_TO_CANONICAL,
    TARGET,
)

# Columnas con las que se guarda y se compara cada fila: las 11 variables y el resultado.
ROW_COLUMNS = (*FEATURE_COLUMNS, TARGET)
CANONICAL_TO_RAW = {canonical: raw for raw, canonical in RAW_TO_CANONICAL.items()}
CANONICAL_TO_RAW["education_level"] = CANONICAL_TO_RAW["degree"]
RECORD_LINES = "record_lines"  # clave en DataFrame.attrs con la línea física de cada fila


class DatasetValidationError(ValueError):
    """El archivo completo no se puede usar. `problems` lista cada incumplimiento."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("Dataset inválido: " + "; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class InvalidRow:
    line: int  # Línea física del archivo donde empieza la fila (la cabecera es la línea 1).
    reasons: list[str]


@dataclass(frozen=True)
class CheckedRows:
    """Resultado de revisar un CSV: filas válidas (con nombres del sistema) e inválidas."""

    valid: pd.DataFrame
    invalid: list[InvalidRow]
    ignored_columns: list[str]

    @property
    def received(self) -> int:
        return len(self.valid) + len(self.invalid)


@dataclass(frozen=True)
class PreparedDataset:
    features: pd.DataFrame
    target: pd.Series
    report: dict[str, Any] = field(default_factory=dict)


def read_csv(source: Path | BinaryIO) -> pd.DataFrame:
    content = source.read_bytes() if isinstance(source, Path) else source.read()
    try:
        raw = pd.read_csv(io.BytesIO(content))
        lines = record_start_lines(content.decode("utf-8-sig"))
    except (pd.errors.ParserError, UnicodeDecodeError, pd.errors.EmptyDataError) as error:
        raise DatasetValidationError([f"el archivo no es un CSV legible ({error})"]) from None
    # Línea física donde empieza cada fila, para que los errores apunten a la línea real del
    # archivo aunque haya líneas en blanco o celdas entre comillas con saltos de línea.
    if lines is not None and len(lines) == len(raw):
        raw.attrs[RECORD_LINES] = lines
    return raw


def record_start_lines(text: str) -> list[int] | None:
    """Línea (contando desde 1) en la que empieza cada fila de datos; None si no se puede leer."""
    reader = csv.reader(io.StringIO(text, newline=""))
    starts: list[int] = []
    previous_end = 0
    try:
        for record in reader:
            start, previous_end = previous_end + 1, reader.line_num
            if record:  # pandas también salta las líneas en blanco
                starts.append(start)
    except csv.Error:
        return None
    return starts[1:]  # la primera es la cabecera


def check_rows(raw: pd.DataFrame) -> CheckedRows:
    """Revisa cada fila del CSV y separa las válidas de las inválidas."""
    missing = sorted(set(RAW_TO_CANONICAL) - set(raw.columns))
    if missing:
        raise DatasetValidationError([f"faltan columnas: {', '.join(missing)}"])
    if raw.empty:
        raise DatasetValidationError(["el archivo no tiene filas"])

    data = raw[list(RAW_TO_CANONICAL)].rename(columns=RAW_TO_CANONICAL)
    reasons: dict[Any, list[str]] = {}

    def mark(mask: pd.Series, reason: str) -> None:
        for index in mask.index[mask]:
            reasons.setdefault(index, []).append(reason)

    for feature in NUMERIC_FEATURES:
        column = CANONICAL_TO_RAW[feature.name]
        numbers = pd.to_numeric(data[feature.name], errors="coerce")
        mark(data[feature.name].notna() & numbers.isna(), f"{column}: no es un número")
        out_of_range = numbers.notna() & ~numbers.between(feature.minimum, feature.maximum)
        mark(out_of_range, f"{column}: fuera del rango {feature.minimum:g} a {feature.maximum:g}")
        data[feature.name] = numbers.astype(float)

    target_column = CANONICAL_TO_RAW[TARGET]
    target = pd.to_numeric(data[TARGET], errors="coerce")
    mark(~target.isin([0, 1]), f"{target_column}: debe ser 0 o 1")
    data[TARGET] = target

    data["education_level"] = data.pop("degree").map(EDUCATION_LEVEL_BY_DEGREE)
    for name, allowed in CATEGORICAL_FEATURES.items():
        mark(~data[name].isin(allowed), f"{CANONICAL_TO_RAW[name]}: valor no permitido")

    is_invalid = data.index.isin(list(reasons))
    valid = data.loc[~is_invalid, list(ROW_COLUMNS)].reset_index(drop=True)
    valid[TARGET] = valid[TARGET].astype(int)
    # Sin el dato de read_csv (p. ej. un DataFrame armado en memoria) se asume una línea por fila.
    lines = raw.attrs.get(RECORD_LINES) or [position + 2 for position in range(len(raw))]
    invalid = [
        InvalidRow(line=lines[position], reasons=reasons[index])
        for position, index in enumerate(data.index)
        if index in reasons
    ]
    return CheckedRows(
        valid=valid,
        invalid=invalid,
        ignored_columns=sorted(set(raw.columns) - set(RAW_TO_CANONICAL)),
    )


def row_hash(row: Mapping[Any, Any]) -> str:
    """Huella SHA-256 de una fila: las 11 variables y el resultado, en un orden fijo."""
    parts = []
    for column in ROW_COLUMNS:
        value = row[column]
        if value is None or (isinstance(value, float) and pd.isna(value)):
            parts.append("")
        elif column == TARGET:
            parts.append(str(int(value)))
        elif isinstance(value, int | float):
            # "+ 0.0" convierte -0.0 en 0.0: los dos ceros son el mismo dato.
            parts.append(repr(float(value) + 0.0))
        else:
            parts.append(str(value))
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def prepare(raw: pd.DataFrame) -> PreparedDataset:
    """Desde un CSV: descarta filas inválidas y duplicadas y separa variables y resultado."""
    checked = check_rows(raw)
    unique = checked.valid.drop_duplicates(ignore_index=True)
    features, target = split_features_and_target(unique)
    report = {
        "rows_received": checked.received,
        "rows_invalid": len(checked.invalid),
        "rows_duplicated": len(checked.valid) - len(unique),
        **describe(features, target),
    }
    return PreparedDataset(features=features, target=target, report=report)


def split_features_and_target(rows: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    return rows[list(FEATURE_COLUMNS)], rows[TARGET].astype(int)


def describe(features: pd.DataFrame, target: pd.Series) -> dict[str, Any]:
    """Resumen de los datos de entrenamiento que se guarda junto a cada modelo."""
    # Los nulos numéricos se imputan dentro del Pipeline (sin fuga de datos); aquí solo se cuentan.
    nulls = features.isna().sum()
    return {
        "training_rows": len(features),
        "class_balance": {
            str(label): round(float(share), 4)
            for label, share in target.value_counts(normalize=True).sort_index().items()
        },
        "imputed_nulls": {str(name): int(count) for name, count in nulls.items() if count},
        "excluded_columns": list(EXCLUDED_COLUMNS),
    }
