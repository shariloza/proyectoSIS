"""Genera los CSV de la demostración a partir del dataset principal.

Uso (desde backend/):
    uv run python scripts/demo_files.py

Como pidió el docente, el dataset se parte en 60 %, 30 % y 10 % para cargarlo por partes y ver
cómo cambian las métricas. Antes de partirlo se mezclan las filas (con semilla fija): el archivo
original viene ordenado y una parte tomada solo del principio no representa al resto.

Crea en data/pruebas/:
  1-parte-60.csv          60 % del dataset
  2-ejemplo-200-filas.csv el ejemplo del docente: 120 filas nuevas (salen de la parte del 10 %),
                          30 que ya están en la parte del 60 % y 50 con errores a propósito
  3-parte-30.csv          30 % del dataset
  4-parte-10.csv          10 % restante (incluye las 120 filas nuevas del archivo 2)
"""

from pathlib import Path

import pandas as pd

from app.machine_learning.dataset import check_rows

PROJECT = Path(__file__).resolve().parents[2]
DATASET = PROJECT / "data" / "raw" / "student_depression_dataset.csv"
OUTPUT = PROJECT / "data" / "pruebas"

SHUFFLE_SEED = 42
SHARES = (0.6, 0.3)  # el 10 % es lo que queda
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
    dataset = pd.read_csv(DATASET).sample(frac=1, random_state=SHUFFLE_SEED)
    first_cut = int(len(dataset) * SHARES[0])
    second_cut = first_cut + int(len(dataset) * SHARES[1])
    part_60 = dataset.iloc[:first_cut]
    part_30 = dataset.iloc[first_cut:second_cut]
    part_10 = dataset.iloc[second_cut:]

    valid_10 = only_valid(part_10)
    new_rows = valid_10.iloc[:NEW_ROWS]
    duplicated_rows = only_valid(part_60).sample(DUPLICATED_ROWS, random_state=1)
    invalid_rows = with_errors(valid_10.iloc[NEW_ROWS : NEW_ROWS + INVALID_ROWS])
    example_200 = pd.concat([new_rows, duplicated_rows, invalid_rows]).sample(
        frac=1, random_state=2
    )

    OUTPUT.mkdir(parents=True, exist_ok=True)
    for old_file in OUTPUT.glob("*.csv"):
        old_file.unlink()
    files = {
        "1-parte-60.csv": part_60,
        "2-ejemplo-200-filas.csv": example_200,
        "3-parte-30.csv": part_30,
        "4-parte-10.csv": part_10,
    }
    for name, rows in files.items():
        rows.to_csv(OUTPUT / name, index=False)
        print(f"generado {OUTPUT / name} ({len(rows)} filas)")


if __name__ == "__main__":
    main()
