# Guion de la demostración al profesor

Duración estimada: 20 minutos. Los pasos siguen, en orden, las correcciones del profesor:
1. La base de datos empieza vacía.
2. El primer entrenamiento sale de un CSV cargado desde la interfaz, y todo se guarda en la
   base (sin archivos).
3. Cada nuevo CSV se revisa fila por fila: inválidas, duplicadas y nuevas, con el mensaje de
   conteo.
4. Cada predicción guarda el resultado de la IA y el resultado real.
5. El entrenamiento usa todo, y las métricas cambian.

Después de cada paso se muestra la base de datos en pgAdmin.

## 0. Antes de que llegue el profesor (5 min)

1. Abre Docker Desktop y espera a que diga *Engine running*.
2. En la carpeta del proyecto, empieza desde una base vacía:
   ```powershell
   docker compose down -v
   docker compose up -d --build --wait
   ```
3. Abre **http://127.0.0.1:8080**. El pie de página debe decir "No hay un modelo activo".
4. Abre **pgAdmin**. La primera vez, registra el servidor: clic derecho en **Servers** →
   **Register** → **Server...**

   | Pestaña | Campo | Valor |
   |---|---|---|
   | General | Name | `Riesgo de depresión` (cualquier nombre) |
   | Connection | Host name/address | `127.0.0.1` |
   | Connection | Port | `5432` |
   | Connection | Maintenance database | `depression_risk` |
   | Connection | Username | `POSTGRES_USER` del archivo `.env` |
   | Connection | Password | `POSTGRES_PASSWORD` del `.env` (marca **Save password**) |

   Pulsa **Save**. Las tablas están en **Servers → Riesgo de depresión → Databases →
   depression_risk → Schemas → public → Tables**.

   - **Para las consultas:** clic derecho en `depression_risk` → **Query Tool**. Pega la consulta
     y pulsa **F5** (o el botón ▶). Si tienes varias consultas, selecciona solo la que quieres
     antes de pulsar F5.
   - **Para mostrar una tabla completa:** clic derecho en la tabla → **View/Edit Data** →
     **All Rows**.
   - **Después de cada carga:** vuelve a ejecutar la consulta (F5). pgAdmin no refresca solo.

5. Cierra programas pesados y los contenedores de otros proyectos. El entrenamiento necesita memoria.

### Archivos de la demo (carpeta `data/pruebas/`, salen del dataset principal)

Si la carpeta no existe (por ejemplo, en un clon nuevo), créala desde `backend/`:

```powershell
uv run python scripts/demo_files.py
```

| Archivo | Contenido | Resultado al cargarlo (comprobado con el sistema) | Filas en la base |
|---|---|---|---|
| `1-carga-inicial-80.csv` | Primer 80 % del dataset | 22 320 enviadas: **22 285 cargadas**, 0 duplicadas, 35 inválidas | **22 285** |
| `2-carga-200-filas.csv` | **El ejemplo del profesor**: 120 filas nuevas, 30 que ya estaban y 50 con errores | **Se enviaron 200 filas para carga: se cargaron 120 filas exitosamente, 30 filas no fueron cargadas por duplicidad y 50 eran inválidas.** | **22 405** (22 285 + 120) |
| `3-carga-resto-20.csv` | Último 20 % del dataset (incluye las 120 de antes) | 5581 enviadas: **5452 cargadas, 120 duplicadas**, 9 inválidas | **27 857** |
| `1-carga-inicial-80.csv` otra vez | Prueba de duplicados | **0 cargadas, 22 285 duplicadas**, 35 inválidas | 27 857 (no cambia) |

> Por qué el primer archivo tiene el 80 % y no 5000 filas: con 5000 filas el modelo queda
> **rechazado** (F1 macro 0,765, menor que 0,78) y un modelo rechazado no se puede activar. Con
> el 80 % pasa todos los criterios. Si el profesor pregunta, es una buena muestra de que los
> criterios de aceptación funcionan.

Resultado del ensayo completo (9/12/2026):

| Modelo | Filas | ROC-AUC (test) | F1 macro | Estado |
|---|---|---|---|---|
| v1 | 22 285 (carga inicial) | 0,867 | 0,791 | APPROVED → activado |
| v2 | 27 858 (todas las cargas + 1 predicción con resultado real) | 0,870 | 0,787 | APPROVED |

Cada entrenamiento tardó unos 2 minutos.

## Paso 1. "La base de datos inicialmente debe estar vacía"

En pgAdmin, abre el **Query Tool** y ejecuta (F5):

```sql
SELECT
  (SELECT COUNT(*) FROM training_rows)   AS filas_entrenamiento,
  (SELECT COUNT(*) FROM dataset_uploads) AS cargas,
  (SELECT COUNT(*) FROM model_versions)  AS modelos,
  (SELECT COUNT(*) FROM predictions)     AS predicciones;
```

Todo debe dar **0**. En la web, el pie de página dice "No hay un modelo activo" y la
**Evaluación** avisa que todavía no hay modelo.

> **Qué decir:** "La base empieza vacía. No hay ningún archivo en el servidor; todo se va a
> guardar en estas tablas de PostgreSQL. Ni siquiera hay modelo: el primero sale del CSV que
> carguemos ahora."

## Paso 2. "El primer entrenamiento debe realizarse cargando un CSV desde la UI"

**Iniciar sesión** → **Datos** → elige `1-carga-inicial-80.csv` → **Cargar y revisar**.

> **Qué decir mientras carga (unos 10 s):**
> 1. "Primero se revisa el archivo entero: que sea un CSV y que tenga todas las columnas. Solo
>    por eso se rechazaría completo."
> 2. "Después revisa **fila por fila**: que los números lo sean, que estén en su rango (edad de
>    18 a 60, escalas de 1 a 5, CGPA mayor que 0), que las categorías sean válidas y que
>    Depression sea 0 o 1. Si una fila falla, se cuenta como inválida con su línea y su motivo."
> 3. "A cada fila válida le calcula una **huella SHA-256** con las 11 variables y el resultado,
>    y la compara con las que ya están en la base."
> 4. "Se inserta con `ON CONFLICT DO NOTHING`: si la huella ya existe, no se guarda y se cuenta
>    como duplicada. La columna `row_hash` es única, así que la base misma impide duplicados."
> 5. "El archivo CSV **no se guarda**. Solo quedan sus filas y el resumen de la carga."

Muestra el mensaje y abre **"Ver por qué se rechazaron las filas inválidas"** (las 35 vienen así
en el dataset original). Luego, en pgAdmin (F5):

```sql
SELECT original_filename, rows_received AS enviadas, rows_loaded AS cargadas,
       rows_duplicated AS duplicadas, rows_invalid AS invalidas, created_at
FROM dataset_uploads ORDER BY created_at;

SELECT COUNT(*) AS filas_en_la_base FROM training_rows;   -- 22 285
```

Ahora el primer entrenamiento: **Entrenamiento** → **Entrenar el primer modelo** (unos 2 min).

> **Qué decir:** "El entrenamiento corre en un *worker* aparte, así la página no se bloquea.
> Usa todas las filas de la base. Compara 4 modelos y evalúa el ganador con 8 criterios de
> aceptación definidos antes de entrenar. Ningún modelo se activa solo: lo activa el
> administrador después de revisarlo."

Revisa el candidato (métricas y criterios) y pulsa **Activar**.

```sql
SELECT version, algorithm, status, training_row_count, trained_at, activated_at
FROM model_versions;
```

> **Qué decir:** "El modelo también está **en la base**, en la columna `serialized_model`. No
> hay archivos `.pkl` en el disco. **Todos los registros se almacenan en la base de datos.**"

## Paso 3. "2do, 3er... archivo cargado": el ejemplo de las 200 filas

**Datos** → `2-carga-200-filas.csv` → **Cargar y revisar**. Debe aparecer exactamente:

> **Se enviaron 200 filas para carga: se cargaron 120 filas exitosamente, 30 filas no fueron
> cargadas por duplicidad y 50 eran inválidas.**

Abre "Ver por qué se rechazaron…" para mostrar los motivos de las 50 inválidas (edad escrita
con letras, CGPA 0, "Others" en sueño, Depression = 2, presión académica 9).

```sql
SELECT COUNT(*) AS filas_en_la_base FROM training_rows;   -- 22 405 = 22 285 + 120

-- Ninguna fila repetida (debe salir vacío):
SELECT row_hash, COUNT(*) FROM training_rows GROUP BY row_hash HAVING COUNT(*) > 1;

-- De qué carga vino cada fila:
SELECT u.original_filename, COUNT(*) AS filas
FROM training_rows r JOIN dataset_uploads u ON u.id = r.upload_id
GROUP BY u.original_filename;
```

> **Qué decir:** "Como en su ejemplo: teníamos 22 285, llegaron 200, entraron solo las 120
> nuevas. Las 30 duplicadas y las 50 inválidas se contaron y se muestran, pero no se guardaron."

Si el profesor pide **cargar algo dos veces**, vuelve a subir `1-carga-inicial-80.csv`: 0
cargadas y 22 285 duplicadas; el conteo de la base no cambia.

## Paso 4. "Para cada predicción, 2 columnas de resultado"

1. **Evaluación** → llena el formulario → **Estimar mi nivel de riesgo**.
2. Muestra el resultado y el aviso de que **no es un diagnóstico**.
3. En "¿Conoces el resultado real?", pulsa una opción.

```sql
SELECT created_at, predicted_class AS resultado_ia, actual_class AS resultado_real,
       probability, risk_band, input_features
FROM predictions ORDER BY created_at DESC LIMIT 5;
```

> **Qué decir:** "Cada predicción es una fila con **dos columnas de resultado**: el que genera la
> IA (`predicted_class`) y el real que ingresa el usuario (`actual_class`). Las predicciones con
> resultado real se suman al próximo entrenamiento."

En **Historial** se ven las columnas *Resultado IA* y *Resultado real*; el administrador puede
corregir el resultado real. En **Datos**, "Predicciones con resultado real" sube a 1.

## Paso 5. "El entrenamiento es todo esto" y las métricas cambian

1. **Datos** → `3-carga-resto-20.csv` → 5452 cargadas y 120 duplicadas (las 120 nuevas del
   paso 3 ya estaban). La base queda con **27 857** filas.
2. **Entrenamiento**: dice que hay filas nuevas desde el último modelo. Pulsa **Re-entrenar**.
3. Cuando termine, la tabla de comparación muestra **v1 frente a v2**: más filas y métricas
   distintas (en el ensayo, ROC-AUC 0,867 → 0,870).

```sql
SELECT version, status, training_row_count,
       data_summary->>'rows_from_uploads'     AS filas_de_csv,
       data_summary->>'rows_from_predictions' AS filas_de_predicciones,
       metrics->'test'->>'roc_auc'            AS roc_auc,
       metrics->'test'->>'f1_macro'           AS f1_macro
FROM model_versions ORDER BY trained_at;
```

> **Qué decir:** "El nuevo modelo se entrenó con las filas de todas las cargas **más** la
> predicción que tiene resultado real: eso es 'entrenamiento es todo esto'. Además se compara
> con el modelo activo (criterio C9): si fuera peor, quedaría rechazado."

4. Pulsa **Activar** en v2. Si el profesor lo pide, **Volver a la versión anterior** (rollback).

## 6. Respuestas a las preguntas técnicas

**¿Qué tipo de problema es?** Clasificación binaria supervisada: el objetivo `Depression` vale
0 o 1. No es regresión, porque no predecimos una cantidad sino una clase. El modelo además da la
probabilidad de la clase 1.

**¿Qué técnica usaron?** La metodología CRISP-ML(Q).
- **División de los datos:** estratificada en 70 % entrenamiento, 15 % validación y 15 % test,
  con semilla 42.
- **Búsqueda de hiperparámetros:** con `GridSearchCV`, validación cruzada de 5 pliegues y
  ROC-AUC como métrica.
- **Elección:** gana el mejor en validación. Si dos quedan a menos de 0,005, se elige el más
  simple.
- **Test:** solo se usa una vez, al final.

**¿Qué variables descartaron y por qué?**

| Variable | Por qué se descartó |
|---|---|
| `Have you ever had suicidal thoughts ?` | Muy predictiva, pero es un dato extremadamente sensible; pedirla no es ético. No se usa ni se guarda |
| `City` | 52 valores, unos 22 son basura (nombres de persona, "3.0"); además hay riesgo de sesgo geográfico |
| `Profession` | 99,9 % dice "Student": no aporta información |
| `Work Pressure`, `Job Satisfaction` | Casi todos valen 0 |
| `id` | Es solo un identificador |

**¿Qué filas se eliminan?** Hay 44 filas inválidas: "Others" en sueño (18) o en alimentación
(12), un 0 en escalas de 1 a 5 (presión 9, satisfacción 10) y CGPA = 0 (9). Algunas filas tienen
más de un problema.

**¿Qué transformaciones usaron y por qué?** Todas van dentro de un `Pipeline` de scikit-learn,
así que se aprenden solo con los datos de entrenamiento (sin fuga de datos) y se aplican igual
al predecir.

| Variables | Transformación | Por qué |
|---|---|---|
| Edad, CGPA, presión académica, satisfacción con el estudio, horas de estudio/trabajo, estrés financiero | Imputación con la **mediana** y **estandarización** (`StandardScaler`) | Estrés financiero tiene 3 vacíos; la mediana resiste valores extremos. La regresión logística necesita variables en la misma escala |
| Duración del sueño, hábitos alimenticios | **Codificación ordinal** (`OrdinalEncoder`) en su orden natural, y escala | Tienen orden (menos de 5 h < 5-6 h < 7-8 h < más de 8 h) |
| Género, antecedentes familiares | **One-hot** con una sola columna (`drop="first"`) | Son sí/no; una columna basta |
| `Degree` | Agrupada de 28 títulos a 5 niveles (secundaria, pregrado, posgrado, doctorado, otro) y luego **one-hot** | Muchos títulos con pocos casos generalizan mal |

**¿Qué modelos compararon y con qué hiperparámetros?**

| Modelo | Hiperparámetros probados | Mejor | ROC-AUC validación |
|---|---|---|---|
| Dummy (línea base) | — | — | 0,500 |
| **Regresión logística** | C = 0,1 · 1 · 10 | **C = 0,1** | **0,869** |
| Random Forest (300 árboles) | max_depth = 8 · 16; min_samples_leaf = 5 · 20 | 16 / 20 | 0,864 |
| HistGradientBoosting | learning_rate = 0,05 · 0,1; max_leaf_nodes = 15 · 31 | 0,05 / 15 | 0,869 |

**¿Por qué regresión logística?** Empata con el boosting (diferencia menor que 0,005) y es más
simple, interpretable, rápida y liviana.

**¿Qué métricas usan y cuál es la más importante?**
- **ROC-AUC** es la principal. Mide qué tan bien separa a quienes tienen depresión de quienes
  no, sin depender del umbral. En test da 0,870.
- **Recall de la clase 1** es la más importante en la práctica. De los que sí tienen depresión,
  ¿a cuántos detecta? Da 0,851. Aquí no detectar un caso es peor que una falsa alarma.
- **Precisión de la clase 1** (0,811) responde: cuando dice "riesgo", ¿cuántas veces acierta?
- **F1 macro** (0,788) equilibra ambas clases.
- **Brecha de recall entre hombres y mujeres** (0,005) revisa que el modelo sea justo.

**Criterios de aceptación** (definidos antes de entrenar):

| Criterio | Exigencia |
|---|---|
| C1 | ROC-AUC ≥ 0,85 |
| C2 | Recall de la clase 1 ≥ 0,80 |
| C3 | Precisión de la clase 1 ≥ 0,75 |
| C4 | F1 macro ≥ 0,78 |
| C5 | Supera al Dummy por 0,25 |
| C6 | Brecha entre géneros ≤ 0,05 |
| C7 | Diferencia entre validación y test ≤ 0,03 |
| C8 | Latencia ≤ 100 ms |
| C9 | (Solo re-entrenamiento) no empeora más de 0,01 frente al modelo activo |

**¿Se guarda el CSV?** No. Se guardan sus filas válidas y nuevas en `training_rows`, y un
resumen de la carga en `dataset_uploads` (huella del archivo, conteos y motivos de las filas
inválidas).

## Dónde está cada cosa

| Qué | Dónde |
|---|---|
| Revisión fila por fila y huella | `backend/src/app/machine_learning/dataset.py` |
| Guardado en la base y conteo | `backend/src/app/modules/datasets/application/service.py` |
| Transformaciones | `backend/src/app/machine_learning/features.py` |
| Modelos e hiperparámetros | `backend/src/app/machine_learning/training.py` |
| Criterios de aceptación | `backend/src/app/machine_learning/evaluation.py` |
| Script de entrenamiento | `backend/src/app/machine_learning/train.py` |
| Datos de entrenamiento (CSV y predicciones) | `backend/src/app/modules/datasets/application/training_data.py` |
| Swagger de la API | http://127.0.0.1:8000/docs |
| Métricas del modelo v1 | [model-card.md](model-card.md) |
