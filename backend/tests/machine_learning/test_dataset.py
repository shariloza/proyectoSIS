import pandas as pd
import pytest

from app.machine_learning.dataset import (
    DatasetValidationError,
    check_rows,
    prepare,
    row_hash,
)
from app.machine_learning.schema import FEATURE_COLUMNS, TARGET

SUICIDAL = "Have you ever had suicidal thoughts ?"


def reasons_of(raw: pd.DataFrame, position: int) -> list[str]:
    """Motivos de invalidez de la fila en `position` (0 = primera fila de datos)."""
    invalid = {row.line: row.reasons for row in check_rows(raw).invalid}
    return invalid.get(position + 2, [])


def test_valid_rows_keep_only_model_columns(raw: pd.DataFrame) -> None:
    checked = check_rows(raw)

    assert tuple(checked.valid.columns) == (*FEATURE_COLUMNS, TARGET)
    assert checked.received == len(raw)


def test_excluded_columns_are_ignored_and_never_kept(raw: pd.DataFrame) -> None:
    checked = check_rows(raw)

    assert SUICIDAL in checked.ignored_columns
    assert SUICIDAL not in checked.valid.columns
    assert "City" in checked.ignored_columns


@pytest.mark.parametrize(
    ("column", "value", "reason"),
    [
        ("Sleep Duration", "Others", "Sleep Duration: valor no permitido"),
        ("CGPA", 0.0, "CGPA: fuera del rango 0.01 a 10"),
        ("Academic Pressure", 0.0, "Academic Pressure: fuera del rango 1 a 5"),
        ("Age", "veinte", "Age: no es un número"),
        ("Degree", "Astronauta", "Degree: valor no permitido"),
        ("Depression", 2, "Depression: debe ser 0 o 1"),
        ("Depression", None, "Depression: debe ser 0 o 1"),
    ],
)
def test_each_invalid_row_is_counted_with_its_reason(
    raw: pd.DataFrame, column: str, value: str | float | None, reason: str
) -> None:
    dirty = raw.astype({column: object})
    dirty.loc[0, column] = value

    checked = check_rows(dirty)

    assert reason in reasons_of(dirty, 0)
    assert checked.received == len(raw)
    assert len(checked.valid) + len(checked.invalid) == len(raw)


def test_one_bad_row_does_not_reject_the_file(raw: pd.DataFrame) -> None:
    dirty = raw.copy()
    dirty.loc[: len(dirty) // 2, "Dietary Habits"] = "Others"

    checked = check_rows(dirty)

    # La muestra real ya trae algunas filas inválidas además de las alteradas aquí.
    assert len(checked.invalid) >= len(dirty) // 2 + 1
    assert len(checked.valid) == len(dirty) - len(checked.invalid)
    assert len(checked.valid) > 0


def test_empty_numeric_values_are_kept_to_be_imputed(raw: pd.DataFrame) -> None:
    sample = raw.copy()
    sample.loc[0, "Financial Stress"] = None

    checked = check_rows(sample)

    assert not checked.invalid or 2 not in {row.line for row in checked.invalid}
    assert checked.valid["financial_stress"].isna().sum() >= 1


def test_degree_is_grouped_into_education_level(raw: pd.DataFrame) -> None:
    sample = raw.copy()
    sample.loc[0, "Degree"] = "PhD"
    sample.loc[1, "Degree"] = "Class 12"

    levels = check_rows(sample).valid["education_level"]

    assert levels.iloc[0] == "doctorate"
    assert levels.iloc[1] == "secondary"


def test_missing_columns_reject_the_whole_file(raw: pd.DataFrame) -> None:
    with pytest.raises(DatasetValidationError, match="faltan columnas: CGPA"):
        check_rows(raw.drop(columns=["CGPA"]))


def test_file_without_rows_is_rejected(raw: pd.DataFrame) -> None:
    with pytest.raises(DatasetValidationError, match="no tiene filas"):
        check_rows(raw.head(0))


def test_row_hash_identifies_equal_rows(raw: pd.DataFrame) -> None:
    rows = check_rows(raw).valid.to_dict("records")
    first = rows[0]

    assert row_hash(first) == row_hash(first.copy())
    assert row_hash(first) != row_hash(first | {TARGET: 1 - first[TARGET]})
    assert row_hash(first | {"age": 21}) == row_hash(first | {"age": 21.0})


def test_prepare_drops_invalid_and_repeated_rows(raw: pd.DataFrame) -> None:
    repeated = pd.concat([raw, raw.head(5)], ignore_index=True)
    repeated.loc[0, "CGPA"] = 0.0

    result = prepare(repeated)

    assert result.report["rows_received"] == len(raw) + 5
    assert result.report["rows_invalid"] >= 1
    assert result.report["rows_duplicated"] >= 4
    assert len(result.features) == len(result.target)
    assert SUICIDAL in result.report["excluded_columns"]
