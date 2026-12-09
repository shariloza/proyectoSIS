# Guion de la demostración al profesor

Duración estimada: 25 minutos. El profesor pedirá:
- cargar el dataset de forma incremental;
- cargar una parte dos veces para ver si se detectan los duplicados;
- revisar la base de datos después de cada paso;
- hacer una predicción;
- explicar las decisiones técnicas.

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

### Archivos de prueba (carpeta `data/pruebas/`, salen del dataset principal)

| Archivo | Contenido | Resultado esperado al cargarlo |
|---|---|---|
| `3-dataset-parte-A-60.csv` | Primer 60 % del dataset (filas 1 a 16 740) | 16 740 enviadas: **16 710 cargadas**, 0 duplicadas, 30 inválidas |
| `4-dataset-parte-B-60.csv` | Último 60 % (desde la fila 11 161). **Repite el 20 % del medio** | 16 741 enviadas: **11 147 cargadas, 5 567 duplicadas**, 27 inválidas |
| `data/raw/student_depression_dataset.csv` | Dataset completo | 27 901 enviadas: **0 cargadas, 27 857 duplicadas**, 44 inválidas |
| `1-carga-inicial-5000.csv` y `2-carga-200-filas.csv` | El ejemplo del profesor | 5000; luego **120 nuevas, 30 duplicadas, 50 inválidas** (total 5120) |

Las cifras de las partes A y B se comprobaron con el sistema real. Después de A y B, la base
tiene **27 857 filas**: todas las filas válidas del dataset, sin ninguna repetida.

## 1. Mostrar que la base empieza vacía

En pgAdmin, abre el **Query Tool** y ejecuta (F5):

```sql
SELECT
  (SELECT COUNT(*) FROM training_rows)   AS filas_entrenamiento,
  (SELECT COUNT(*) FROM dataset_uploads) AS cargas,
  (SELECT COUNT(*) FROM model_versions)  AS modelos,
  (SELECT COUNT(*) FROM predictions)     AS predicciones;
```

Todo debe dar **0**.

> **Qué decir:** "La base empieza vacía. No hay ningún archivo en el servidor; todo lo que
> usemos se va a guardar en estas tablas de PostgreSQL."

## 2. Primera carga: parte A (60 %)

Entra en **Iniciar sesión** → **Datos** → elige `3-dataset-parte-A-60.csv` → **Cargar y revisar**.

> **Qué decir mientras carga (unos 10 s):**
> 1. "Primero se revisa el archivo entero: que sea un CSV y que tenga todas las columnas. Solo
>    por eso se rechazaría completo."
> 2. "Después revisa **fila por fila**: que los números lo sean, que estén en su rango (edad de
>    18 a 60, escalas de 1 a 5, CGPA mayor que 0), que las categorías sean válidas y que
>    Depression sea 0 o 1. Si una fila falla, se cuenta como inválida con su línea y su motivo."
> 3. "A cada fila válida le calcula una **huella SHA-256** con las 11 variables y el resultado."
> 4. "La inserta en la base con `ON CONFLICT DO NOTHING`. Si la huella ya existe, la base no la
>    guarda y la contamos como duplicada. La columna `row_hash` es única, así que la base de
>    datos misma impide duplicados."
> 5. "El archivo CSV **no se guarda**. Solo quedan sus filas y el resumen de la carga."

Muestra el mensaje y abre **"Ver por qué se rechazaron las filas inválidas"**. Luego, en el Query Tool de pgAdmin (F5):

```sql
SELECT original_filename, rows_received AS enviadas, rows_loaded AS cargadas,
       rows_duplicated AS duplicadas, rows_invalid AS invalidas, created_at
FROM dataset_uploads ORDER BY created_at;

SELECT COUNT(*) AS filas_en_la_base FROM training_rows;   -- 16 710
```

## 3. Segunda carga: parte B (repite un 20 %)

Carga `4-dataset-parte-B-60.csv`. Mensaje esperado: **11 147 cargadas, 5 567 duplicadas, 27 inválidas**.

> **Qué decir:** "Esta parte repite el 20 % que ya estaba cargado. El sistema lo detectó: 5 567
> filas no se cargaron por duplicidad. Ahora la base tiene 16 710 + 11 147 = 27 857 filas."

```sql
SELECT COUNT(*) AS filas_en_la_base FROM training_rows;   -- 27 857

-- Prueba de que no hay ninguna fila repetida (debe salir vacío):
SELECT row_hash, COUNT(*) FROM training_rows GROUP BY row_hash HAVING COUNT(*) > 1;

-- De qué carga vino cada fila:
SELECT u.original_filename, COUNT(*) AS filas
FROM training_rows r JOIN dataset_uploads u ON u.id = r.upload_id
GROUP BY u.original_filename;
```

Si el profesor pide repetir una carga, sube el **dataset completo**: deben salir 0 cargadas y
27 857 duplicadas.

## 4. Primer entrenamiento y activación

**Entrenamiento** → **Entrenar el primer modelo**. Tarda varios minutos: aprovecha para
responder las preguntas de la sección 7.

> **Qué decir:** "El entrenamiento corre en un *worker* aparte, así la página no se bloquea.
> Usa todas las filas de la base más las predicciones que tengan resultado real. Compara 4
> modelos y evalúa el ganador con 8 criterios de aceptación definidos antes de entrenar."

Cuando termine, revisa el candidato (métricas y criterios) y pulsa **Activar**.

> **Qué decir:** "Ningún modelo se activa solo, tampoco el primero. Lo activa el administrador
> después de revisarlo."

```sql
SELECT version, algorithm, status, training_row_count, trained_at, activated_at
FROM model_versions;
```

El modelo se guarda **dentro de la base**, en la columna `serialized_model`. No es un archivo
`.pkl` en el disco.

## 5. Predicción y resultado real

1. **Evaluación** → llena el formulario → **Estimar mi nivel de riesgo**.
2. Muestra el resultado y el aviso de que **no es un diagnóstico**.
3. En "¿Conoces el resultado real?", pulsa una opción.

```sql
SELECT created_at, predicted_class AS resultado_ia, actual_class AS resultado_real,
       probability, risk_band, input_features
FROM predictions ORDER BY created_at DESC LIMIT 5;
```

> **Qué decir:** "Cada predicción es una fila con **dos columnas de resultado**: el de la IA
> (`predicted_class`) y el real que ingresó el usuario (`actual_class`). Las predicciones con
> resultado real se suman al próximo entrenamiento."

4. En **Historial** se ven las columnas *Resultado IA* y *Resultado real*. El administrador puede
   corregir el resultado real.
5. En **Datos**, el total para entrenar ahora es 27 857 más las predicciones con resultado real.

## 6. Re-entrenamiento (si hay tiempo)

**Entrenamiento** → **Re-entrenar**. El candidato se compara además con el modelo activo
(criterio C9). Se puede activar o volver a la versión anterior (**rollback**).

## 7. Respuestas a las preguntas técnicas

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
