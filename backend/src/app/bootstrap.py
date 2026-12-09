"""Inicialización idempotente: `python -m app.bootstrap`.

Solo crea el administrador inicial (ADMIN_EMAIL / ADMIN_PASSWORD) si no existe.
La base de datos queda sin datos ni modelos: el primer entrenamiento se hace cargando un CSV
desde la interfaz, y el administrador activa el modelo resultante.
"""

import logging

from app.config import get_settings
from app.modules.auth.application.service import AuthService
from app.modules.auth.infrastructure.security import PasswordHasher, TokenService
from app.shared.database import create_session_factory
from app.shared.logging import configure_logging

logger = logging.getLogger("app.bootstrap")


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    sessions = create_session_factory(settings.database_url)
    tokens = TokenService(
        settings.jwt_secret.get_secret_value(),
        settings.jwt_issuer,
        settings.jwt_audience,
        settings.jwt_expire_minutes,
    )

    with sessions.begin() as session:
        auth = AuthService(session, PasswordHasher(), tokens)
        if auth.ensure_admin(settings.admin_email, settings.admin_password.get_secret_value()):
            logger.info("administrador inicial creado")


if __name__ == "__main__":
    main()
