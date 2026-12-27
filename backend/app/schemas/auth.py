from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.models.user import UserRole

# As long as users.username is.
MAX_USERNAME_LENGTH = 50


class RegisterRequest(BaseModel):
    username: str = Field(min_length=1, max_length=MAX_USERNAME_LENGTH)
    password: str = Field(min_length=8)


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)
    # The account's API tokens (for MCP) stop working too, unless told not
    # to: whoever had the old password may have made one.
    revoke_api_tokens: bool = True


class UpdateUsernameRequest(BaseModel):
    new_username: str = Field(min_length=1, max_length=MAX_USERNAME_LENGTH)

    @field_validator("new_username", mode="before")
    @classmethod
    def strip_username(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        stripped = value.strip()
        if not stripped:
            raise ValueError("Username is required")
        return stripped


class NewLogin(BaseModel):
    """What the device that has just signed in keeps. A browser has the
    same in its cookies."""

    access_token: str
    refresh_token: str
    # Kept when signing out, and sent (X-Device-Token) when signing in to
    # this account again: guesses made elsewhere do not lock this device.
    device_token: str


class LoginResponse(NewLogin):
    id: str
    username: str
    role: UserRole
    is_active: bool
    # Native clients build their whole user object from this response (and
    # cache it for offline starts) — keep it a superset of what the UI
    # gates on, or buttons silently vanish on iOS.
    can_download: bool
    can_upload: bool
    is_demo: bool = False


class RefreshResponse(BaseModel):
    access_token: str
    # Seconds the access token is good for (what to give its cookie).
    expires_in: int
