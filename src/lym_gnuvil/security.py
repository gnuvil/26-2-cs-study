import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from lym_gnuvil.config import Settings, get_settings

ADMIN_USERNAME = "admin"

# HTTP Basic: the browser (and Swagger's "Authorize" button) shows a
# username/password prompt and resends it with every request.
# Note: without HTTPS the password travels unencrypted (only base64-encoded).
basic = HTTPBasic(realm="gnuvil admin")


def require_admin(
    credentials: Annotated[HTTPBasicCredentials, Depends(basic)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Dependency for write endpoints. Raises unless the admin password matches."""
    if settings.admin_password is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="관리자 비밀번호가 설정되지 않았습니다 (GNUVIL_ADMIN_PASSWORD).",
        )
    # compare_digest takes the same time whether the first or last character
    # differs, so an attacker can't guess the password one character at a time.
    user_ok = secrets.compare_digest(credentials.username.encode(), ADMIN_USERNAME.encode())
    password_ok = secrets.compare_digest(
        credentials.password.encode(),
        settings.admin_password.get_secret_value().encode(),
    )
    if not (user_ok and password_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="관리자 아이디 또는 비밀번호가 틀렸습니다.",
            headers={"WWW-Authenticate": 'Basic realm="gnuvil admin"'},
        )


AdminOnly = Depends(require_admin)

# auto_error=False: a missing Authorization header gives None instead of a 401.
optional_basic = HTTPBasic(realm="gnuvil admin", auto_error=False)


def is_admin(
    credentials: Annotated[HTTPBasicCredentials | None, Depends(optional_basic)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> bool:
    """For public endpoints that show more to the admin. Never raises."""
    if credentials is None or settings.admin_password is None:
        return False
    user_ok = secrets.compare_digest(credentials.username.encode(), ADMIN_USERNAME.encode())
    password_ok = secrets.compare_digest(
        credentials.password.encode(),
        settings.admin_password.get_secret_value().encode(),
    )
    return user_ok and password_ok


IsAdmin = Annotated[bool, Depends(is_admin)]
