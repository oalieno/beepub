from typing import Annotated, Any

from fastapi import Cookie, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import HTTPConnection

from app.database import get_db
from app.models.user import User, UserRole
from app.services import sessions
from app.services.auth import decode_token


def not_signed_in() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def claims_of(request: HTTPConnection) -> dict[str, Any] | None:
    """What the request's access token says — from the Authorization
    header (the app, and the page server's own calls) or else the cookie
    (the web). None without one that this server signed and that has not
    run out. Asked twice of a request that brings a body: here for the
    route, and before the body is read (sign_in_first.py)."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        jwt_token = auth_header[7:]
    else:
        jwt_token = request.cookies.get("token")
    payload = decode_token(jwt_token) if jwt_token else None
    if payload is None or payload.get("sub") is None:
        return None
    # Refresh tokens cannot be used to authenticate normal API calls.
    # Tokens issued before the refresh-token feature have no "type" claim,
    # so default to "access" for backward compatibility.
    if payload.get("type", "access") != "access":
        return None
    return payload


async def get_current_user(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    # (Read by claims_of; named here for the API's description.)
    token: str | None = Cookie(None),
) -> User:
    """Accept auth from Authorization header or HttpOnly token cookie."""
    payload = claims_of(request)
    if payload is None:
        raise not_signed_in()
    user_id = payload["sub"]

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise not_signed_in()
    # The token only names a login; the login has to still be there.
    session = await sessions.find_session(db, payload.get("sid"), user_id)
    if session is None:
        raise not_signed_in()
    await sessions.touch(db, session)
    request.state.session_id = str(session.id)
    return user


async def require_admin(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    if current_user.role != UserRole.admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required"
        )
    return current_user
