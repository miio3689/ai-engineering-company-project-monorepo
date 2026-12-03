"""JWT configuration and authenticated-user dependency."""

import logging
import os
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt

from . import services_auth
from .models import UserResponse, UserRole

JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")
if JWT_SECRET_KEY is None or len(JWT_SECRET_KEY.strip()) < 32:
    raise ValueError(
        "JWT_SECRET_KEY is required and must contain at least 32 characters "
        "(excluding surrounding whitespace)."
    )
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES") or "30")
if ACCESS_TOKEN_EXPIRE_MINUTES < 1:
    raise ValueError("ACCESS_TOKEN_EXPIRE_MINUTES must be a positive integer")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def create_access_token(user: UserResponse) -> str:
    expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=ACCESS_TOKEN_EXPIRE_MINUTES
    )
    payload = {
        "user_uuid": user.id,
        "user_created_at": user.created_at.isoformat(),
        "exp": expires_at,
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def get_current_user(token: str = Depends(oauth2_scheme)) -> UserResponse:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="No se pudo validar el token.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
        user_uuid = int(payload["user_uuid"])
    except (JWTError, KeyError, TypeError, ValueError) as exc:
        raise unauthorized from exc

    user = services_auth.obtener_usuario_por_id(user_uuid)
    if (
        user is None
        or not user.is_active
        or payload.get("user_created_at") != user.created_at.isoformat()
    ):
        raise unauthorized
    return user


# ---------------------------------------------------------------- roles (OWASP A01)
#
# Anyone can open an account with POST /users and it is always created with the
# "user" role. Before this check every authenticated account could also delete
# suppliers, change their rates, approve RFP sections as the CEO or list every
# user's email. Privileged operations now require an explicit role:
#
#   user     read-only access to the backoffice data, own profile, the assistant
#   manager  operational writes: suppliers, inventory orders, RFP sections, pipeline runs
#   admin    everything above + user management, supplier deletion, CEO approval
#
# Roles are only granted by an admin (PUT /users/{id}) or promote_admin.py.

_access_logger = logging.getLogger("api.access_control")


def require_roles(*roles: UserRole) -> Callable[..., UserResponse]:
    """Dependency: the authenticated user must have one of ``roles`` (403 otherwise)."""
    allowed = frozenset(role.value for role in roles)

    def dependency(current_user: UserResponse = Depends(get_current_user)) -> UserResponse:
        role = getattr(current_user, "role", None)
        if getattr(role, "value", role) not in allowed:
            _access_logger.warning(
                "Access denied (user_id=%s, role=%s, required=%s).",
                getattr(current_user, "id", None),
                getattr(role, "value", role),
                ",".join(sorted(allowed)),
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Tu rol no permite realizar esta operación.",
            )
        return current_user

    return dependency


require_manager = require_roles(UserRole.manager, UserRole.admin)
require_admin = require_roles(UserRole.admin)
