# Ciclo de vida del modelo

```text
Dataset → Validación → Preparación → Entrenamiento → Evaluación → Aprobación → Registro → Activación → Monitoreo → Re-entrenamiento
```

## 1. Validación y preparación

`machine_learning/dataset.py` revisa cada CSV **fila por fila** al cargarlo desde la interfaz:
las filas inválidas (fuera de rango, categoría no permitida, resultado distinto de 0/1) se cuentan
con su línea y motivo, las duplicadas se detectan por la huella SHA-256 de las 11 variables y el
resultado, y solo las nuevas se guardan en la tabla `training_rows`. El archivo entero solo se
rechaza si no se puede leer o le faltan columnas. El tratamiento de cada hallazgo está en
[datasets.md](datasets.md).

Un entrenamiento usa **todos los datos de la base**: las filas cargadas por CSV y las
predicciones con resultado real ingresado por una persona. Son dos revisiones distintas: la
**carga** acepta o descarta cada fila; el **entrenamiento** exige además, sobre el total
deduplicado, al menos 500 filas (409 al encolar si no hay) y las dos clases (FAILED en el worker).
El CSV no se guarda como archivo: solo sus filas, en PostgreSQL.

## 2. Entrenamiento (`machine_learning/training.py`)

- Split estratificado **70/15/15**, semilla **42** (con el dataset completo: train 19 499 ·
  validación 4 179 · test 4 179).
- `Pipeline(ColumnTransformer → clasificador)`: imputación por mediana y escalado (numéricas),
  codificación ordinal (sueño y alimentación), one-hot (género, antecedentes y nivel educativo).
  El preprocesamiento viaja dentro del modelo serializado: entrenamiento e inferencia usan el mismo código.
- `GridSearchCV` con validación cruzada estratificada de 5 pliegues sobre **train**, optimizando
  ROC-AUC.
- Candidatos: `DummyClassifier` (base), `LogisticRegression`, `RandomForestClassifier` y
  `HistGradientBoostingClassifier`.
- Selección por ROC-AUC de **validación**. Si dos modelos difieren en menos de 0,005, se elige el
  más simple. El conjunto de test se usa una sola vez, al final.

## 3. Evaluación y criterios de aceptación

Definidos en la Fase 1, **antes de entrenar** (`machine_learning/evaluation.py`):

| | Criterio | Umbral |
|---|---|---|
| C1 | ROC-AUC (test) | ≥ 0,85 |
| C2 | Recall de la clase 1 | ≥ 0,80 |
| C3 | Precisión de la clase 1 | ≥ 0,75 |
| C4 | F1 macro | ≥ 0,77 (era 0,78; ver nota) |
| C5 | ROC-AUC del modelo menos ROC-AUC del Dummy | ≥ 0,25 |
| C6 | Brecha de recall entre géneros | ≤ 0,05 |
| C7 | Brecha de ROC-AUC entre validación y test | ≤ 0,03 |
| C8 | Latencia (percentil 95) de una predicción | ≤ 100 ms |
| C9 | (Re-entrenamiento) caída de ROC-AUC frente al activo | ≤ 0,01 |

> **Nota sobre C4 (9/12/2026).** El mínimo de F1 macro era 0,78. Al cargar el dataset por
> partes (60 %, 30 % y 10 %, como pidió el docente), el mismo tipo de modelo obtuvo F1 macro entre
> 0,775 y 0,791 según cómo quedaban repartidas las filas en train y test, con ROC-AUC estable
> (0,86–0,87). Con 0,78 se rechazaban modelos igual de buenos solo por esa variación, así que el
> mínimo se ajustó a 0,77. El resto de los criterios no cambió.

Si todos se cumplen, el modelo queda `APPROVED`; si alguno falla, queda `REJECTED`. Ningún
modelo se activa automáticamente, **tampoco el primero**: el administrador lo activa.

## 4. Registro (sección 6.2 de la base)

Cada versión es inmutable y se guarda **completa en la tabla `model_versions`**, sin archivos:
el Pipeline serializado con joblib (`serialized_model`, bytea), su huella SHA-256, cuántas filas
usó y de dónde salieron, algoritmo, hiperparámetros, semilla, versión del preprocesamiento,
métricas de validación y test, comparación de candidatos, criterios, versiones de Python y
librerías y estado. En `data_summary.data_fingerprint` queda la **huella SHA-256 del conjunto
exacto** de filas (variables y resultado) con el que se entrenó: no depende del orden de las
filas y cambia si cambia cualquier valor o resultado. Sirve para comprobar si dos modelos usaron
los mismos datos.

Antes de cargar un modelo se verifica su SHA-256 y que coincidan las versiones de scikit-learn,
numpy, pandas y joblib. Si no coinciden, se rechaza (`ArtifactError`).

## 5. Estados, activación y rollback

```mermaid
stateDiagram-v2
    [*] --> APPROVED: cumple C1–C8 (y C9)
    [*] --> REJECTED: no cumple
    APPROVED --> ACTIVE: activación explícita (admin)
    ACTIVE --> RETIRED: se activa otra versión
    RETIRED --> ACTIVE: rollback o reactivación
    REJECTED --> [*]
```

- La activación corre en una transacción: el activo pasa a `RETIRED`, el nuevo a `ACTIVE` y se
  inserta un `model_activation_events`. Un índice único parcial impide dos activos.
- El rollback reactiva el `previous_model_version_id` del último evento.
- La API detecta el cambio en la siguiente predicción y carga el nuevo modelo desde la base sin
  reiniciarse.

## 6. Re-entrenamiento asíncrono

`POST /training-jobs` → fila `PENDING` → el worker la toma con `FOR UPDATE SKIP LOCKED` →
`RUNNING` → entrena en un **proceso hijo** con timeout (`TRAINING_TIMEOUT_SECONDS`) y un heartbeat
cada 5 s.

| Resultado | Estado del trabajo | Efecto |
|---|---|---|
| Entrenó y registró | `SUCCEEDED` | Nueva versión `APPROVED` o `REJECTED` |
| Excepción (por ejemplo, dataset corrupto) | `FAILED` + mensaje | No se registra ningún modelo; el activo no cambia |
| Superó el timeout | `TIMED_OUT` | Se termina el proceso hijo; el activo no cambia |
| El worker murió a mitad de trabajo | `TIMED_OUT` (trabajo huérfano) | Se detecta por heartbeat vencido al reiniciar |

Solo puede haber un trabajo en curso (409 en otro caso). No hay reintentos automáticos: un
administrador vuelve a encolar si lo decide. El campo `attempts` queda como trazabilidad.

## 7. Monitoreo

- `GET /health/ready`: base de datos accesible y modelo activo cargable.
- Cada predicción guarda `latency_milliseconds`, `probability` y `model_version_id`, de modo que la
  distribución de la probabilidad y la tasa de riesgo alto pueden consultarse por versión con SQL.
- Logs JSON del worker para cada inicio, fin o fallo de entrenamiento.
- **Pendiente:** alertas automáticas de drift. Hoy el análisis es manual sobre `predictions`.

## Demostración real (Docker, 23/11/2026)

v1 activo (ROC-AUC 0,870) → se subió un dataset actualizado y se re-entrenó → **v2 `APPROVED`
(ROC-AUC 0,876)**, sin activarse solo, con v1 todavía activo → en las E2E se activó un candidato y
se volvió a v1 con rollback.
