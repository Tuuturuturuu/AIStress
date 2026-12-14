"""Shared FastAPI dependencies for authentication and authorization."""

import hmac
import os

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app import models
from app.auth import SESSION_COOKIE_NAME, get_session_user_id
from app.database import get_db
from app.passwords import verify_password


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> models.User:
    try:
        user_id = get_session_user_id(request.cookies.get(SESSION_COOKIE_NAME))
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503, detail="Authentication is not configured."
        ) from exc
    if user_id is None:
        raise HTTPException(status_code=401, detail="The session is invalid.")
    user = db.get(models.User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="The session is invalid.")
    return user


def get_optional_current_user(
    request: Request,
    db: Session,
) -> models.User | None:
    try:
        user_id = get_session_user_id(request.cookies.get(SESSION_COOKIE_NAME))
    except RuntimeError:
        return None
    if user_id is None:
        return None
    user = db.get(models.User, user_id)
    if user is None or not user.is_active:
        return None
    return user


def require_admin(
    request: Request,
    db: Session = Depends(get_db),
) -> models.User | None:
    configured_key = os.getenv("ADMIN_PANEL_KEY", "")
    supplied_key = request.headers.get("X-Admin-Key", "")
    if configured_key and supplied_key and hmac.compare_digest(
        supplied_key, configured_key
    ):
        return None

    user = get_current_user(request, db)
    if user.role != models.UserRole.ADMIN:
        raise HTTPException(
            status_code=403, detail="You are not allowed to access this resource."
        )
    return user


def verify_current_password(user: models.User, current_password: str) -> None:
    if not verify_password(current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="The current password is incorrect.")
