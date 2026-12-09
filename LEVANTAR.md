# Cómo levantar el sistema (paso a paso)

Guía para quien clona el repositorio por primera vez y quiere ver el sistema funcionando.
Toma unos 10 minutos, más lo que tarde el primer entrenamiento.

## 1. Requisitos

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) abierto y en marcha.
- Unos 3 GB de RAM libres. Con menos, el entrenamiento y el inicio de sesión se vuelven lentos.
- El archivo `data/raw/student_depression_dataset.csv`. Viene en el repositorio y también se
  descarga de Kaggle ("Student Depression Dataset").

## 2. Configurar el `.env`

```powershell
Copy-Item .env.example .env        # en bash: cp .env.example .env
```

Abre `.env` y reemplaza **todos** los valores que dicen `CAMBIAR`:

| Variable | Qué poner |
|---|---|
| `POSTGRES_PASSWORD` | Una contraseña de al menos 12 caracteres |
| `JWT_SECRET` | El resultado de `python -c "import secrets; print(secrets.token_hex(32))"` |
| `ADMIN_EMAIL` | El correo con el que entrarás como administrador |
| `ADMIN_PASSWORD` | Una contraseña de al menos 12 caracteres |

Si falta un valor o no es válido, la API no arranca y el log lo explica.

## 3. Levantar

```powershell
docker compose up -d --build --wait
docker compose ps                  # db, api, worker y web deben decir "healthy"
```

La primera vez tarda varios minutos porque construye las imágenes. El arranque aplica las
migraciones y crea el administrador del `.env`.

| Qué | Dirección |
|---|---|
| **Aplicación web** | **http://127.0.0.1:8080** |
| Swagger (API interactiva) | http://127.0.0.1:8000/docs |
| Estado de la API | http://127.0.0.1:8000/api/v1/health/live |

## 4. Primer uso: la base empieza vacía

No hay datos ni modelo hasta que el administrador los cargue:

1. Entra con **Iniciar sesión** usando `ADMIN_EMAIL` y `ADMIN_PASSWORD`.
2. En **Datos**, sube el CSV con **Cargar y revisar**. Cada fila se revisa y se muestra el
   conteo: con el dataset completo se cargan 27 857 filas y 44 son inválidas. Si subes el mismo
   archivo otra vez, todas salen como duplicadas y no se carga nada.
3. En **Entrenamiento**, pulsa **Entrenar el primer modelo**. Tarda varios minutos y la pantalla
   muestra el avance.
4. Revisa las métricas del candidato y pulsa **Activar**. El modelo no se activa solo.
5. Ya se puede hacer una **Evaluación**. Después del resultado, la persona puede registrar su
   resultado real, y el administrador puede registrarlo o corregirlo desde **Historial**.
6. Las predicciones con resultado real se suman a los datos del siguiente **Re-entrenar**.

## 5. Ver la base con pgAdmin

Crea un servidor nuevo con estos datos:

| Campo | Valor |
|---|---|
| Host | `127.0.0.1` |
| Puerto | `5432` (o el `POSTGRES_PORT` del `.env`) |
| Base de datos | `depression_risk` |
| Usuario / contraseña | `POSTGRES_USER` / `POSTGRES_PASSWORD` del `.env` |

Las tablas principales son `dataset_uploads`, `training_rows`, `training_jobs`,
`model_versions` y `predictions`. Su detalle está en [docs/base-de-datos.md](docs/base-de-datos.md).

## 6. Operación diaria

```powershell
docker compose stop                # apagar sin perder datos
docker compose start               # volver a encender
docker compose logs -f api worker  # ver qué está pasando
docker compose down -v             # borrar TODO (datos y modelos) y empezar de cero
```

## 7. Problemas comunes

| Síntoma | Causa y solución |
|---|---|
| `port is already allocated` | Otro programa usa el puerto 8080, 8000 o 5432. Ciérralo, o cambia `POSTGRES_PORT` en el `.env` si el conflicto es con un PostgreSQL local |
| La migración 0003 falla diciendo que hay datos antiguos | La base viene de una versión anterior que guardaba archivos. Ejecuta `docker compose down -v` y vuelve a levantar |
| El inicio de sesión o el entrenamiento son muy lentos | Falta memoria. Cierra otros contenedores y programas pesados |
| "Todavía no hay un modelo activo" en la evaluación | Falta el paso 4: activar un modelo en **Entrenamiento** |
| No aparece el botón de entrenar | Se necesitan al menos 500 filas válidas cargadas |
| `docker` no se reconoce en la terminal | Abre Docker Desktop, o abre una terminal nueva después de instalarlo |

Para desarrollar sin Docker, o para correr las pruebas, consulta el [README](README.md).
