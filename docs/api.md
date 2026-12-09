# API REST

- Documento Swagger/OpenAPI 3.1: [openapi.json](openapi.json). Se regenera con
  `cd backend && uv run python -m app.openapi ../docs/openapi.json`, y un test de contrato falla si
  queda desactualizado.
- Swagger interactivo: http://127.0.0.1:8000/docs (con el sistema levantado).
- Prefijo: `/api/v1`. Formato: JSON. Autenticación de administración: `Authorization: Bearer <JWT>`.

## Endpoints

La interfaz web consume **los 17 endpoints**; la última columna indica en qué pantalla.

| Método | Ruta | Acceso | Respuesta | Pantalla de la interfaz |
|---|---|---|---|---|
| POST | `/predictions` | Público (30/min por IP) | 201 predicción + aviso | Evaluación (enviar formulario) |
| PUT | `/predictions/{id}/actual-result` `{actual_class}` | Público una vez (30/min por IP) · Admin siempre | Confirmación mínima, sin el perfil | Evaluación ("¿Conoces el resultado real?") · Historial (columna Resultado real) |
| GET | `/predictions?page&size&model_version_id` | Admin | Página del historial (IA y real) | Historial |
| GET | `/models/active` | Público | Versión activa con métricas y criterios | Métricas del modelo · Entrenamiento |
| GET | `/models` | Admin | Versiones registradas | Métricas del modelo · Entrenamiento |
| GET | `/models/{id}` | Admin | Detalle de una versión | Entrenamiento (revisar candidato) |
| POST | `/models/{id}/activate` | Admin | Activa una versión APPROVED/RETIRED | Entrenamiento (Activar) |
| POST | `/models/rollback` | Admin | Vuelve a la versión activa anterior | Entrenamiento (Volver a la versión anterior) |
| POST | `/datasets` (multipart `file`) | Admin | 201 conteos de la carga fila por fila y mensaje | Datos (Cargar y revisar) |
| GET | `/datasets` | Admin | Historial de cargas | Datos |
| GET | `/datasets/summary` | Admin | Filas disponibles para entrenar | Datos · Entrenamiento |
| POST | `/training-jobs` | Admin | 202 trabajo PENDING (entrena con toda la base) | Entrenamiento (Entrenar / Re-entrenar) |
| GET | `/training-jobs` | Admin | Últimos 20 trabajos | Entrenamiento |
| GET | `/training-jobs/{id}` | Admin | Estado, error y modelo resultante | Entrenamiento (seguimiento en vivo) |
| POST | `/auth/login` | Público (5/min por IP) | JWT y su duración | Administración (login) |
| GET | `/health/live` | Público | El proceso responde | Pie de página: "Servicio de IA en línea" |
| GET | `/health/ready` | Público | Base de datos y modelo activo listos | Pie de página: "base de datos y modelo listos" |

## Ejemplo: carga de un CSV

```http
POST /api/v1/datasets
Authorization: Bearer <JWT>
Content-Type: multipart/form-data; boundary=…

file=@nuevos.csv
```

```json
{
  "rows_received": 200,
  "rows_loaded": 120,
  "rows_duplicated": 30,
  "rows_invalid": 50,
  "message": "Se enviaron 200 filas para carga: se cargaron 120 filas exitosamente, 30 filas no fueron cargadas por duplicidad y 50 eran inválidas.",
  "invalid_rows": [{ "line": 152, "reasons": ["CGPA: fuera del rango 0.01 a 10"] }],
  "ignored_columns": ["City", "Have you ever had suicidal thoughts ?", "id"]
}
```

El archivo no se guarda: las filas nuevas pasan a la tabla `training_rows`. Solo se rechaza el
archivo entero (422) si no es un CSV legible, no tiene filas o le faltan columnas.

## Ejemplo: resultado real

```http
PUT /api/v1/predictions/05c36489-a990-410e-b543-927e504ff4ab/actual-result
Content-Type: application/json

{ "actual_class": 1 }
```

Quien hizo la predicción puede registrarlo una sola vez sin cuenta; un segundo intento sin
token responde 409. Con token de administrador se puede registrar, confirmar o corregir
siempre. Solo los resultados registrados o confirmados por un administrador
(`actual_confirmed: true` en el historial) se suman al siguiente entrenamiento; lo reportado sin
cuenta queda pendiente (`pending_confirmation` en `/datasets/summary`). Sin cuenta,
comparte el límite de 30 solicitudes por minuto e IP de las predicciones (429 si se supera).

La respuesta es solo una confirmación; no devuelve los datos del perfil:

```json
{ "id": "05c36489-…", "prediction": 1, "actual_class": 1, "actual_recorded_at": "2026-12-09T15:10:00Z" }
```

## Ejemplo: predicción

```http
POST /api/v1/predictions
Content-Type: application/json

{
  "gender": "Female", "age": 21, "grade_point_average": 7.5,
  "academic_pressure": 4, "study_satisfaction": 2, "work_study_hours": 9,
  "financial_stress": 4, "sleep_duration": "5-6 hours", "dietary_habits": "Moderate",
  "education_level": "undergraduate", "family_history": "No"
}
```

```json
{
  "id": "05c36489-a990-410e-b543-927e504ff4ab",
  "prediction": 1,
  "probability": 0.9383,
  "risk_band": "HIGH",
  "model_version": "v1",
  "disclaimer": "Este resultado es una estimación estadística con fines académicos y NO es un diagnóstico. …",
  "created_at": "2026-11-24T20:31:59.426219Z"
}
```

| Campo | Tipo | Valores |
|---|---|---|
| `gender` | enum | `Male`, `Female` |
| `age` | int | 18–60 |
| `grade_point_average` | float | 0,01–10 |
| `academic_pressure`, `study_satisfaction`, `financial_stress` | int | 1–5 |
| `work_study_hours` | int | 0–12 |
| `sleep_duration` | enum | `Less than 5 hours`, `5-6 hours`, `7-8 hours`, `More than 8 hours` |
| `dietary_habits` | enum | `Unhealthy`, `Moderate`, `Healthy` |
| `education_level` | enum | `secondary`, `undergraduate`, `postgraduate`, `doctorate`, `other` |
| `family_history` | enum | `No`, `Yes` |

Los campos adicionales se rechazan (`extra = forbid`). Así nadie puede enviar, por ejemplo, la
pregunta sobre pensamientos suicidas.

## Errores

Todas las respuestas de error usan el mismo formato:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Los datos enviados no son válidos.",
    "details": [{ "field": "age", "message": "Input should be greater than or equal to 18" }],
    "request_id": "f4775c86d97541758730f5fa441c596b"
  }
}
```

| HTTP | `code` | Cuándo |
|---|---|---|
| 401 | `UNAUTHORIZED` | Sin token, token inválido o expirado, credenciales incorrectas |
| 403 | `FORBIDDEN` | Token válido sin rol de administrador |
| 404 | `NOT_FOUND` | Recurso inexistente o sin modelo activo (`/models/active`) |
| 409 | `CONFLICT` | Menos de 500 filas para entrenar, entrenamiento en curso, activación no permitida, resultado real ya registrado |
| 413 | `PAYLOAD_TOO_LARGE` | Archivo mayor que `MAX_UPLOAD_MEGABYTES` |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | El archivo no es CSV |
| 422 | `VALIDATION_ERROR` | Entrada inválida o CSV ilegible / sin columnas (`details` lista cada problema) |
| 429 | `RATE_LIMITED` | Límite de solicitudes superado |
| 503 | `SERVICE_UNAVAILABLE` | Sin modelo activo (p. ej. base recién instalada) o base de datos caída |
| 500 | `INTERNAL_ERROR` | Error no controlado; queda en el log con su `request_id` |

Cada respuesta incluye la cabecera `X-Request-ID`, que también aparece en los logs.
