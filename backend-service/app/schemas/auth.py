"""
Authentication Schemas
"""

import re
from typing import Literal, Optional
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.schemas.user import UserResponse
from app.schemas.email_address import reject_email_domain_typo


def _fits_bcrypt(v: str) -> str:
    # bcrypt hashes at most 72 bytes and bcrypt 5 raises past that, which surfaced as a 500.
    if len(v.encode("utf-8")) > 72:
        raise ValueError("Password must be at most 72 bytes")
    return v


class RegisterRequest(BaseModel):
    """Registration request."""
    email: EmailStr
    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=8, max_length=100)
    display_name: Optional[str] = Field(None, max_length=100)
    # UI language, for the verification email sent before onboarding has
    # saved the learner's native language.
    locale: str | None = Field(None, max_length=16)

    @field_validator("email")
    @classmethod
    def validate_email_domain(cls, value: str) -> str:
        return reject_email_domain_typo(value)

    @field_validator('username')
    @classmethod
    def validate_username(cls, v: str) -> str:
        if not re.match(r'^[a-zA-Z0-9._-]+$', v):
            raise ValueError(
                'Username may only contain letters (a-z, A-Z), digits, dots, underscores, or hyphens'
            )
        return v

    @field_validator('password')
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if not re.search(r'[A-Z]', v):
            raise ValueError('Password must contain at least 1 uppercase letter')
        if not re.search(r'[a-z]', v):
            raise ValueError('Password must contain at least 1 lowercase letter')
        if not re.search(r'[0-9]', v):
            raise ValueError('Password must contain at least 1 number')
        if not re.search(r'[!@#$%^&*(),.?":{}|<>_\-+=\[\]\\/~`]', v):
            raise ValueError('Password must contain at least 1 special character')
        return _fits_bcrypt(v)


class RegisterResponse(UserResponse):
    # False when the mail was not attempted (SMTP unset, address undeliverable); the client can
    # then offer "resend" or say so, instead of promising an email that is not coming.
    verification_email_queued: bool = False


class LoginRequest(BaseModel):
    """Login request."""
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    """Token response."""
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class LoginResponse(TokenResponse):
    """Login response with user info."""
    user_id: str
    username: str
    email: str
    role: Optional[str] = "user"  # Role slug: user, admin, super_admin


# "cookie": the refresh token travels in an HttpOnly cookie instead of the JSON body.
SessionTransport = Literal["token", "cookie"]


class RefreshTokenRequest(BaseModel):
    """Refresh token request."""
    refresh_token: Optional[str] = None
    session: SessionTransport = "token"

    @model_validator(mode="after")
    def _token_unless_cookie(self) -> "RefreshTokenRequest":
        if self.session == "token" and not self.refresh_token:
            raise ValueError("refresh_token is required")
        return self


class LogoutRequest(BaseModel):
    """Logout request."""
    refresh_token: Optional[str] = None
    session: str = "token"


class ChangePasswordRequest(BaseModel):
    """Change password request."""
    current_password: str
    new_password: str = Field(..., min_length=8, max_length=100)

    @field_validator('new_password')
    @classmethod
    def validate_bcrypt_length(cls, v: str) -> str:
        return _fits_bcrypt(v)


# ===== New schemas for missing endpoints =====

class GoogleLoginRequest(BaseModel):
    """Google OAuth login request."""
    id_token: str = Field(..., description="Google ID token from client")
    source: Literal["app", "admin"] = Field(default="app", description="Login source: 'app' for Flutter, 'admin' for web admin")
    session: Literal["token", "cookie"] = "token"

class AppleLoginRequest(BaseModel):
    """Sign in with Apple from the app."""
    identity_token: str = Field(..., min_length=1, max_length=8192, description="Apple identity token (JWT)")
    raw_nonce: str = Field(..., min_length=16, max_length=256, description="Nonce whose sha256 the client sent to Apple")
    # Apple shares the name only at the first authorization, and only with the client.
    given_name: str | None = Field(default=None, max_length=64)
    family_name: str | None = Field(default=None, max_length=64)


class FacebookLoginRequest(BaseModel):
    """Facebook login request (via Firebase)."""
    id_token: str = Field(..., description="Firebase ID token from client")
    source: Literal["app", "admin"] = Field(default="app", description="Login source: 'app' for Flutter, 'admin' for web admin")


class FacebookLinkRequest(BaseModel):
    """Merge a Facebook sign-in into the signed-in account."""
    id_token: str = Field(..., description="Firebase ID token of a Facebook sign-in")


class ForgotPasswordRequest(BaseModel):
    """Forgot password request."""
    email: EmailStr


class ChangeUnverifiedEmailRequest(BaseModel):
    """Correct a local account's address before proving inbox ownership."""
    email: EmailStr
    current_password: str = Field(min_length=1, max_length=100)

    @field_validator("email")
    @classmethod
    def validate_email_domain(cls, value: str) -> str:
        return reject_email_domain_typo(value)

    @field_validator("current_password")
    @classmethod
    def validate_password_length(cls, value: str) -> str:
        return _fits_bcrypt(value)


class ResetPasswordRequest(BaseModel):
    """Reset password with token."""
    token: str = Field(..., description="Password reset token from email")
    new_password: str = Field(..., min_length=8, max_length=100)

    @field_validator('new_password')
    @classmethod
    def validate_bcrypt_length(cls, v: str) -> str:
        return _fits_bcrypt(v)


class VerifyEmailRequest(BaseModel):
    """Verify email with token."""
    token: str = Field(..., description="Email verification token")
    issue_session: bool = Field(
        True, description="Legacy app sign-in; browser confirmation pages send false"
    )
    ask_password: bool = Field(
        False, description="The client can ask for a password when the answer is `needs_password`"
    )
    password: Optional[str] = Field(None, max_length=100, description="The password set at registration")
    new_password: Optional[str] = Field(None, min_length=8, max_length=100)

    @field_validator("new_password")
    @classmethod
    def validate_bcrypt_length(cls, v: Optional[str]) -> Optional[str]:
        return None if v is None else _fits_bcrypt(v)


class VerifyEmailResponse(BaseModel):
    """Verify email response.

    The first time an address is verified the response also carries a session, shaped like
    LoginResponse, so the link signs the learner in. Already-verified links carry none.
    """
    verified: bool
    message: str
    # Nothing changed yet: send the registration password, or a new one, with the same token.
    needs_password: bool = False
    has_password: bool = False
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    token_type: Optional[str] = None
    user_id: Optional[str] = None
    username: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None

