# Base de datos

PostgreSQL 16. Todo el esquema se crea con migraciones de Alembic
([backend/migrations](../backend/migrations)). El test `test_migration_matches_records`
garantiza que los modelos de SQLAlchemy (`records.py`) y las migraciones no divergen.

**Todo vive en la base, no hay archivos.** Las filas de entrenamiento, las predicciones y los
modelos entrenados se guardan en tablas. La base empieza vacía (solo con el administrador) y el
primer modelo se entrena cargando un CSV desde la interfaz.

## Dónde se guarda cada cosa

| Qué | Tabla | Columna clave |
|---|---|---|
| Login de administración | `admin_users` | `email`, `password_hash` (Argon2) |
| Cada CSV cargado y lo que pasó con sus filas | `dataset_uploads` | `rows_received`, `rows_loaded`, `rows_duplicated`, `rows_invalid` |
| Datos de entrenamiento (un estudiante por fila) | `training_rows` | las 11 variables, `depression` y `row_hash` (único) |
| Pedidos de entrenamiento procesados por el worker | `training_jobs` | `status` |
| Modelos entrenados (el `.pkl` vive aquí) | `model_versions` | `serialized_model` (bytea), `metrics`, `status` |
| Quién activó qué modelo y cuándo | `model_activation_events` | `action` |
| Predicciones: resultado de la IA y resultado real | `predictions` | `predicted_class`, `actual_class` |

## Diagrama entidad-relación

El mismo diagrama, en formato DBML, con colores y agrupado por tema (Login, Datos de
entrenamiento, Modelos de IA, Predicciones), está en [sql/diagrama.dbml](sql/diagrama.dbml).
Para obtener la imagen: copiar el archivo en [dbdiagram.io](https://dbdiagram.io) y usar
*Export → PNG* o *PDF*.

```mermaid
erDiagram
    admin_users {
        uuid id PK
        varchar(254) email UK
        varchar(255) password_hash "Argon2"
        varchar(20) role "admin"
        boolean is_active
        timestamptz created_at
    }
    dataset_uploads {
        uuid id PK
        varchar(255) original_filename
        varchar(64) file_sha256 "solo informativo"
        bigint size_bytes
        integer rows_received "= cargadas + duplicadas + inválidas"
        integer rows_loaded
        integer rows_duplicated
        integer rows_invalid
        jsonb invalid_rows "línea y motivo"
        jsonb ignored_columns
        uuid uploaded_by FK
        timestamptz created_at
    }
    training_rows {
        bigint id PK
        uuid upload_id FK
        varchar gender
        float age
        float grade_point_average
        float academic_pressure
        float study_satisfaction
        float work_study_hours
        float financial_stress "vacío = se imputa"
        varchar sleep_duration
        varchar dietary_habits
        varchar education_level
        varchar family_history
        smallint depression "resultado real 0/1"
        varchar(64) row_hash UK "evita duplicados"
        timestamptz created_at
    }
    training_jobs {
        uuid id PK
        varchar(20) status "PENDING|RUNNING|SUCCEEDED|FAILED|TIMED_OUT"
        smallint attempts
        text error_message
        uuid requested_by FK
        timestamptz created_at
        timestamptz started_at
        timestamptz heartbeat_at
        timestamptz finished_at
    }
    model_versions {
        uuid id PK
        varchar(20) version UK "v1, v2…"
        uuid training_job_id FK,UK
        integer training_row_count
        jsonb data_summary
        varchar(100) algorithm
        jsonb hyperparameters
        jsonb metrics
        jsonb acceptance_report "C1-C9"
        jsonb dependencies
        varchar(20) preprocessing_version
        integer random_seed
        bytea serialized_model "el modelo entrenado"
        varchar(64) model_sha256
        varchar(20) status "APPROVED|REJECTED|ACTIVE|RETIRED"
        timestamptz trained_at
        timestamptz activated_at
    }
    model_activation_events {
        bigint id PK
        uuid model_version_id FK
        uuid previous_model_version_id FK
        varchar(20) action "ACTIVATE|ROLLBACK"
        uuid performed_by FK
        timestamptz created_at
    }
    predictions {
        uuid id PK
        uuid model_version_id FK
        jsonb input_features "sin datos identificables"
        smallint predicted_class "resultado de la IA"
        numeric probability
        varchar(10) risk_band "LOW|MODERATE|HIGH"
        integer latency_milliseconds
        smallint actual_class "resultado real"
        timestamptz actual_recorded_at
        uuid actual_recorded_by FK
        timestamptz created_at
    }

    admin_users ||--o{ dataset_uploads : carga
    dataset_uploads ||--o{ training_rows : aporta
    admin_users ||--o{ training_jobs : solicita
    training_jobs ||--o| model_versions : produce
    admin_users ||--o{ model_activation_events : ejecuta
    model_versions ||--o{ model_activation_events : historial
    model_versions ||--o{ predictions : genera
    admin_users ||--o{ predictions : corrige
```

## Cómo se revisa una carga de CSV

1. Si el archivo no es un CSV legible, no tiene filas o le faltan columnas, se rechaza entero (422).
2. Cada fila se revisa: rangos numéricos, categorías permitidas, resultado 0/1. Las que fallan se
   cuentan como **inválidas** y se guarda la línea y el motivo en `invalid_rows`.
3. Cada fila válida recibe su huella SHA-256 (`row_hash`) calculada sobre las 11 variables y el
   resultado. `INSERT … ON CONFLICT (row_hash) DO NOTHING` guarda solo las **nuevas**; las que ya
   estaban (o se repiten en el mismo archivo) se cuentan como **duplicadas**.
4. Todo ocurre en una transacción, y el CHECK `rows_received = rows_loaded + rows_duplicated +
   rows_invalid` garantiza que los números del mensaje siempre cuadran.

Ejemplo verificado con el dataset de Kaggle: la primera carga deja 27 857 filas nuevas y 44
inválidas. Cargar el mismo archivo otra vez deja 0 nuevas, 27 857 duplicadas y 44 inválidas.

Las columnas que el modelo no usa (pensamientos suicidas, ciudad, profesión, etc.) se ignoran y
nunca se guardan; quedan listadas en `ignored_columns`.

## Datos de entrenamiento

Un entrenamiento usa **todas** las filas de `training_rows` más las `predictions` con
`actual_class` (resultado real) **y** `actual_recorded_by` (lo registró o confirmó un
administrador). Si `actual_recorded_by` es nulo, el resultado lo reportó el estudiante: se guarda,
pero no entrena. Si una predicción con resultado real coincide con una fila ya cargada, se cuenta
una vez. `model_versions.data_summary` guarda cuántas filas salieron de cada fuente y la huella
del conjunto (`data_fingerprint`).

## Restricciones e índices relevantes

| Objeto | Propósito |
|---|---|
| `uq_training_rows_row_hash` | La misma fila nunca se guarda dos veces |
| `ck_dataset_uploads_row_counts_add_up` | Los conteos de cada carga siempre suman el total enviado |
| `ck_predictions_actual_class_binary` | El resultado real solo puede ser 0 o 1 |
| `uq_model_versions_single_active`: índice único parcial `WHERE status = 'ACTIVE'` | Nunca hay dos modelos activos |
| `uq_training_jobs_single_running`: índice único parcial `WHERE status = 'RUNNING'` | Un solo entrenamiento a la vez |
| `ix_training_jobs_status_created_at` | El worker toma el siguiente trabajo pendiente |
| `ix_predictions_created_at`, `ix_predictions_model_version_created_at` | Historial paginado y filtrado por versión |
| Todas las FK con `ON DELETE RESTRICT` | No se borra historial de forma implícita |
| CHECK de estados, rangos y longitudes de hash | La base valida aunque falle la aplicación |

## Script SQL

[docs/sql/schema.sql](sql/schema.sql) se genera desde las migraciones en modo offline, sin
conectarse a ninguna base:

```bash
cd backend
uv run alembic upgrade head --sql > ../docs/sql/schema.sql
```

## Procedimiento para generar la base

**Opción A, recomendada (Docker):** `docker compose up -d`. El servicio `api` ejecuta
`alembic upgrade head` y luego `python -m app.bootstrap`, que **solo** crea el administrador. La
base queda vacía hasta que se cargue el primer CSV desde la interfaz.

Para volver a empezar desde cero (por ejemplo, antes de una demostración):
`docker compose down -v && docker compose up -d`.

**Opción B, un PostgreSQL propio con el script SQL:**

```bash
createdb -U postgres depression_risk
psql -U postgres -d depression_risk -f docs/sql/schema.sql
```

**Opción C, Alembic directo:** con `POSTGRES_*` en `.env`, ejecutar `cd backend && uv run alembic upgrade head`.

> La migración `0003` pasa los datos y modelos a la base. Como los modelos anteriores vivían en
> disco, se detiene si encuentra datos viejos y pide reiniciar con `docker compose down -v`.

## Ver la base con pgAdmin

Postgres solo escucha en la máquina local (`127.0.0.1`). En pgAdmin: *Register → Server*, con
host `127.0.0.1`, puerto `POSTGRES_PORT`, base `POSTGRES_DB`, usuario `POSTGRES_USER` y la
contraseña `POSTGRES_PASSWORD` del `.env`. Para el diagrama: clic derecho sobre la base →
*ERD For Database*.

## Retención y respaldo

- Las predicciones se conservan; la retención propuesta es de 180 días mediante una purga manual
  documentada, no automática.
- Respaldo: `docker compose exec db pg_dump -U $POSTGRES_USER $POSTGRES_DB > backup.sql`.
  Restauración: `psql … < backup.sql`. Como los modelos están dentro de la base, este respaldo
  incluye todo.
