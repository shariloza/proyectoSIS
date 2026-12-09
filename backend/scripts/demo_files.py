"""Genera los CSV de la demostración a partir del dataset principal.

Uso (desde backend/):
    uv run python scripts/demo_files.py

Crea en data/pruebas/:
  1-carga-inicial-80.csv  primer 80 % del dataset
  2-carga-200-filas.csv   120 filas nuevas, 30 que ya están en la carga inicial y 50 con errores
  3-carga-resto-20.csv    último 20 % del dataset (incluye las 120 nuevas del archivo 2)
"""

from pathlib import Path

import pandas as pd

from app.machine_learning.dataset import check_rows

PROJECT = Path(__file__).resolve().parents[2]
DATASET = PROJECT / "data" / "raw" / "student_depression_dataset.csv"
OUTPUT = PROJECT / "data" / "pruebas"

INITIAL_SHARE = 0.8
NEW_ROWS = 120
DUPLICATED_ROWS = 30
INVALID_ROWS = 50
# Un error distinto por fila inválida, en rotación.
ERRORS = [
    ("Age", "veinte"),
    ("CGPA", 0),
    ("Sleep Duration", "Others"),
    ("Depression", 2),
    ("Academic Pressure", 9),
]


def only_valid(rows: pd.DataFrame) -> pd.DataFrame:
    rows = rows.reset_index(drop=True)
    invalid_positions = [invalid.line - 2 for invalid in check_rows(rows).invalid]
    return rows.drop(index=invalid_positions)


def with_errors(rows: pd.DataFrame) -> pd.DataFrame:
    broken = rows.astype(object)
    for position, index in enumerate(broken.index):
        column, wrong_value = ERRORS[position % len(ERRORS)]
        broken.loc[index, column] = wrong_value
    return broken


def main() -> None:
    dataset = pd.read_csv(DATASET)
    cut = int(len(dataset) * INITIAL_SHARE)
    initial_load, remaining = dataset.iloc[:cut], dataset.iloc[cut:]

    valid_initial = only_valid(initial_load)
    valid_remaining = only_valid(remaining)
    new_rows = valid_remaining.iloc[:NEW_ROWS]
    duplicated_rows = valid_initial.sample(DUPLICATED_ROWS, random_state=1)
    invalid_rows = with_errors(valid_remaining.iloc[NEW_ROWS : NEW_ROWS + INVALID_ROWS])
    two_hundred = pd.concat([new_rows, duplicated_rows, invalid_rows]).sample(
        frac=1, random_state=2
    )

    OUTPUT.mkdir(parents=True, exist_ok=True)
    files = {
        "1-carga-inicial-80.csv": initial_load,
        "2-carga-200-filas.csv": two_hundred,
        "3-carga-resto-20.csv": remaining,
    }
    for name, rows in files.items():
        rows.to_csv(OUTPUT / name, index=False)
        print(f"generado {OUTPUT / name} ({len(rows)} filas)")


if __name__ == "__main__":
    main()
