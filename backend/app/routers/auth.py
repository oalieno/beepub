import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import body_limits, errors
from app.config import settings
from app.database import get_db
from app.deps import get_current_user
from app.models.session import UserSession
from app.models.user import User, UserRole
from app.rate_limit import limiter
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginResponse,
    NewLogin,
    RefreshResponse,
    RegisterRequest,
    UpdateUsernameRequest,
)
from app.schemas.user import UserOut
from app.services import passwords, sessions
from app.services.auth import (
    create_access_token,
    create_device_token,
    decode_token,
    device_named_by,
    issue_tokens,
)
from app.services.new_accounts import start_account
from app.services.settings import get_setting

router = APIRouter(prefix="/api/auth", tags=["auth"], max_body_size=body_limits.SMALL)

ACCESS_COOKIE_NAME = "token"
REFRESH_COOKIE_NAME = "refresh_token"
# The refresh cookie goes with every request, pages included: the page
# server is what notices an access token has run out and asks for a new
# one. (It used to be scoped to /api/auth, so the page server never saw
# it — and a browser was signed out whenever its access cookie expired.)
REFRESH_COOKIE_PATH = "/"
# Where older versions set it; cleared alongside, or it would linger.
LEGACY_REFRESH_COOKIE_PATH = "/api/auth"
# As long as a browser will keep a cookie. Each refresh sets it again.
REFRESH_COOKIE_MAX_AGE = 400 * 24 * 60 * 60
# Says that this browser has signed in to an account before (services/
# login_throttle.py). One for each account, and only for these routes.
DEVICE_COOKIE_PATH = "/api/auth"
DEVICE_COOKIE_MAX_AGE = 400 * 24 * 60 * 60


def _is_demo(user: User) -> bool:
    """Whether this is the account that a demo's visitors share."""
    return settings.demo_mode and user.username == settings.demo_username


def _cookie_secure(request: Request) -> bool:
    # Browsers reject Set-Cookie with Secure over plain http (localhost
    # excepted), so an unconditional Secure flag breaks login entirely for
    # instances reached as http://<lan-ip>:<port>. Follow the scheme of the
    # original request instead: X-Forwarded-Proto, which nginx preserves
    # from any TLS-terminating proxy in front of it. Two proxies may each
    # have written theirs ("https, http"); the first is the browser's. (The
    # page server reads it the same way: frontend/src/hooks.server.ts.)
    forwarded = request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip()
    return (forwarded or request.url.scheme) == "https"


def _set_access_cookie(response: Response, token: str, secure: bool) -> None:
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )


def _set_refresh_cookie(response: Response, token: str, secure: bool) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=REFRESH_COOKIE_MAX_AGE,
        path=REFRESH_COOKIE_PATH,
    )


def _device_cookie(user_id: uuid.UUID) -> str:
    return f"device_{user_id.hex[:12]}"


def _set_device_cookie(
    response: Response, user_id: uuid.UUID, token: str, secure: bool
) -> None:
    response.set_cookie(
        key=_device_cookie(user_id),
        value=token,
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=DEVICE_COOKIE_MAX_AGE,
        path=DEVICE_COOKIE_PATH,
    )


def _known_device(request: Request, user_id: uuid.UUID) -> str | None:
    """The device this is, if it has signed in to this account before. The
    app says so in a header, a browser in a cookie."""
    token = request.headers.get("X-Device-Token") or request.cookies.get(
        _device_cookie(user_id)
    )
    return device_named_by(token, user_id)


def _start_login(
    request: Request, response: Response, user: User, session: UserSession
) -> NewLogin:
    """What the device that signed in is given: its tokens, as cookies for
    a browser and in the answer for the app."""
    access_token, refresh_token = issue_tokens(user.id, session.id)
    device_token = create_device_token(user.id)
    secure = _cookie_secure(request)
    _set_access_cookie(response, access_token, secure)
    _set_refresh_cookie(response, refresh_token, secure)
    if not _is_demo(user):  # (everyone's, and never locked)
        _set_device_cookie(response, user.id, device_token, secure)
    return NewLogin(
        access_token=access_token,
        refresh_token=refresh_token,
        device_token=device_token,
    )


def _clear_auth_cookies(response: Response, secure: bool) -> None:
    # (Secure as the cookies were set: over plain http a browser ignores a
    # Set-Cookie that carries the flag — the deletion too.)
    response.delete_cookie(
        key=ACCESS_COOKIE_NAME, httponly=True, secure=secure, samesite="lax", path="/"
    )
    for path in (REFRESH_COOKIE_PATH, LEGACY_REFRESH_COOKIE_PATH):
        response.delete_cookie(
            key=REFRESH_COOKIE_NAME,
            httponly=True,
            secure=secure,
            samesite="lax",
            path=path,
        )


@router.get("/registration-status")
async def registration_status(db: Annotated[AsyncSession, Depends(get_db)]):
    # Demo hint for the login page. Purely informational: the operator
    # created the account and chose to publish its credentials.
    demo = (
        {"username": settings.demo_username, "password": settings.demo_password}
        if settings.demo_mode
        else None
    )
    first_user = await _awaits_the_first_user(db)
    return {
        "registration_enabled": first_user or await _registration_open(db),
        "first_user": first_user,
        "demo": demo,
    }


# A demo is open to everyone as it is. Nobody can register with it, also
# when it has no accounts yet: that would be its admin.


async def _awaits_the_first_user(db: AsyncSession) -> bool:
    if settings.demo_mode:
        return False
    result = await db.execute(select(func.count(User.id)))
    return result.scalar() == 0


async def _registration_open(db: AsyncSession) -> bool:
    if settings.demo_mode:
        return False
    return await get_setting(db, "registration_enabled") == "true"


async def _role_for_new_account(db: AsyncSession, username: str) -> UserRole:
    """The first account is the admin's. After that registering has to be
    allowed, and the name free — asked in this order: with registration
    closed, this must not tell a stranger which usernames exist."""
    if await _awaits_the_first_user(db):
        return UserRole.admin
    if not await _registration_open(db):
        raise errors.REGISTRATION_CLOSED()
    existing = await db.execute(select(User).where(User.username == username))
    if existing.scalar_one_or_none():
        raise errors.USERNAME_EXISTS(status_code=400)
    return UserRole.user


# Held by the one registering; the number only has to be nobody else's.
_REGISTRATION_LOCK = 7_233_701


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def register(
    request: Request,
    body: RegisterRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    await _role_for_new_account(db, body.username)  # before the work of hashing
    password_hash, kosync_key_hash = await passwords.hashes_of(db, body.password)
    # From here to the commit one at a time, or two who register at once
    # both find that nobody was there before them.
    await db.execute(
        text("SELECT pg_advisory_xact_lock(:lock)"), {"lock": _REGISTRATION_LOCK}
    )
    user = User(
        username=body.username,
        password_hash=password_hash,
        kosync_key_hash=kosync_key_hash,
        role=await _role_for_new_account(db, body.username),
    )
    db.add(user)
    try:
        await start_account(user, db)
        await db.commit()
    except IntegrityError:
        # (An admin adding the same name does not wait for the lock.)
        await db.rollback()
        raise errors.USERNAME_EXISTS(status_code=400) from None
    await db.refresh(user)
    return user


@router.post("/login", response_model=LoginResponse)
@limiter.limit("10/minute")
async def login(
    request: Request,
    response: Response,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    invalid = errors.INVALID_CREDENTIALS()
    username, password = form_data.username, form_data.password
    user = await passwords.find_account(db, username)
    device = _known_device(request, user.id) if user else None
    answer = await passwords.check(db, user, username, password, device=device)
    if answer is passwords.Answer.LOCKED:
        raise errors.TOO_MANY_ATTEMPTS()
    if user is None or answer is passwords.Answer.WRONG:
        raise invalid

    # Accounts that predate kosync support get their sync key on first
    # login — the only later moment the plaintext is available.
    kosync_key_hash = None
    if user.kosync_key_hash is None:
        kosync_key_hash = await passwords.kosync_key_hash_of(db, password)

    # Still the password? It may have been changed while it was checked,
    # and that ended every login there was: this one must not come after.
    if not await passwords.unchanged(
        db, user, lock="change" if kosync_key_hash else "share"
    ):
        raise invalid
    if not user.is_active:
        raise errors.ACCOUNT_DISABLED()
    if kosync_key_hash:
        user.kosync_key_hash = kosync_key_hash
    session = await sessions.open_session(
        db, user.id, request.headers.get("User-Agent")
    )
    await db.commit()
    login = _start_login(request, response, user, session)
    return LoginResponse(
        id=str(user.id),
        username=user.username,
        role=user.role.value,
        is_active=user.is_active,
        can_download=user.can_download,
        can_upload=user.can_upload,
        is_demo=_is_demo(user),
        **login.model_dump(),
    )


@router.post("/refresh", response_model=RefreshResponse)
async def refresh(
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Exchange a valid refresh token for a fresh access token.

    Accepts the refresh token from either the HttpOnly `refresh_token` cookie
    (web) or the `X-Refresh-Token` header (Capacitor / native clients, where
    cookies don't reliably cross the capacitor://localhost ↔ https origin gap).
    """
    invalid = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid refresh token",
    )

    raw = request.headers.get("X-Refresh-Token") or request.cookies.get(
        REFRESH_COOKIE_NAME
    )
    if not raw:
        raise invalid

    # (Refused, a browser keeps its cookies. They are of no use, but by the
    # time it hears so it may have new ones: the person changed their
    # password in another tab.)
    payload = decode_token(raw)
    if payload is None or payload.get("type") != "refresh":
        raise invalid

    user_id = payload.get("sub")
    if not user_id:
        raise invalid

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    session = (
        await sessions.find_session(db, payload.get("sid"), user_id)
        if user is not None and user.is_active
        else None
    )
    if session is None:
        raise invalid

    # Asking for a new access token is using the login: it now runs out a
    # full idle period from here.
    await sessions.touch(db, session, force=True)
    new_access = create_access_token({"sub": str(user.id), "sid": str(session.id)})
    secure = _cookie_secure(request)
    _set_access_cookie(response, new_access, secure)
    # (The same refresh token, set again so the browser keeps it longer.)
    _set_refresh_cookie(response, raw, secure)
    return RefreshResponse(
        access_token=new_access,
        expires_in=settings.access_token_expire_minutes * 60,
    )


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """End this login — on the server, not only on the device: its tokens
    stop working at once, wherever a copy of them may be."""
    auth_header = request.headers.get("Authorization", "")
    candidates = [
        auth_header[7:] if auth_header.startswith("Bearer ") else None,
        request.cookies.get(ACCESS_COOKIE_NAME),
        request.headers.get("X-Refresh-Token"),
        request.cookies.get(REFRESH_COOKIE_NAME),
    ]
    for raw in candidates:
        payload = decode_token(raw) if raw else None
        if payload and payload.get("sid"):
            ended = await sessions.end_session(db, payload["sid"])
            await db.commit()
            unknown = ended is not None and not _known_device(request, ended)
            if unknown and not settings.demo_mode:
                # A login from before devices were told apart.
                token = create_device_token(ended)
                _set_device_cookie(response, ended, token, _cookie_secure(request))
            break
    _clear_auth_cookies(response, _cookie_secure(request))
    return {"ok": True}


@router.put("/username", response_model=UserOut)
async def update_username(
    body: UpdateUsernameRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    # Renaming the shared demo account would break the published
    # credentials for everyone until the next data reset (same reasoning
    # as the change-password guard below).
    if _is_demo(current_user):
        raise HTTPException(
            status_code=403,
            detail="The demo account's username cannot be changed",
        )

    if body.new_username == current_user.username:
        return current_user

    existing = await db.execute(select(User).where(User.username == body.new_username))
    if existing.scalar_one_or_none():
        raise errors.USERNAME_EXISTS(status_code=400)

    current_user.username = body.new_username
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise errors.USERNAME_EXISTS(status_code=400) from None
    await db.refresh(current_user)
    return current_user


@router.put("/change-password", response_model=NewLogin)
async def change_password(
    request: Request,
    response: Response,
    body: ChangePasswordRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Change the password and end every login made with the old one. This
    one too, as somebody may hold a copy of its tokens: the device doing
    the changing is given a new login in its place."""
    # Visitors share the demo account; letting one change the password
    # would lock everyone else out until the next data reset.
    if _is_demo(current_user):
        raise HTTPException(
            status_code=403, detail="The demo account's password cannot be changed"
        )
    # (Counted for this login by itself: strangers cannot keep the account's
    # owner from changing the password.)
    answer = await passwords.check(
        db,
        current_user,
        current_user.username,
        body.current_password,
        device=f"login {request.state.session_id}",
    )
    if answer is passwords.Answer.LOCKED:
        raise errors.TOO_MANY_ATTEMPTS()
    if answer is passwords.Answer.WRONG:
        raise errors.WRONG_PASSWORD()
    hashes = await passwords.hashes_of(db, body.new_password)
    if not await passwords.unchanged(db, current_user, lock="change"):
        raise errors.WRONG_PASSWORD()  # changed elsewhere meanwhile
    await passwords.replace(
        db, current_user, hashes, revoke_api_tokens=body.revoke_api_tokens
    )
    session = await sessions.open_session(
        db, current_user.id, request.headers.get("User-Agent")
    )
    await db.commit()
    return _start_login(request, response, current_user, session)


@router.get("/me", response_model=UserOut)
async def me(current_user: Annotated[User, Depends(get_current_user)]):
    return current_user
