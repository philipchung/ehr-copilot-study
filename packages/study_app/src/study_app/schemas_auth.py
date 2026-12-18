"""Auth and user-management schemas."""

from __future__ import annotations

import re
from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from study_app.models import UserRole
from study_app.schemas_shared import (
    USERNAME_PATTERN,
    APIModel,
    OptionalReason,
    RequiredReason,
    _strip_string,
    normalize_username,
)

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(value: str) -> str:
    normalized = _strip_string(value).lower()
    return normalized


def validate_email(value: str) -> str:
    normalized = normalize_email(value)
    if not normalized:
        raise ValueError("Email is required.")
    if not EMAIL_PATTERN.fullmatch(normalized):
        raise ValueError("A valid email address is required.")
    return normalized


def validate_timezone(value: str) -> str:
    normalized = _strip_string(value)
    if not normalized:
        raise ValueError("Timezone is required.")
    try:
        ZoneInfo(normalized)
    except ZoneInfoNotFoundError as exc:
        raise ValueError("A valid IANA timezone is required.") from exc
    return normalized


class LoginRequest(BaseModel):
    username: str = Field(title="Username or email")
    password: str

    @field_validator("username", mode="before")
    @classmethod
    def strip_username(cls, value: str) -> str:
        return normalize_username(value)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)


class UserCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str
    email: str
    display_name: str
    password: str = Field(min_length=8)
    roles: list[UserRole]
    active_secondary_review_pool: bool = True
    weekly_rater_status_email_enabled: bool = True

    @field_validator("username", mode="before")
    @classmethod
    def strip_username(cls, value: str) -> str:
        return normalize_username(value)

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str) -> str:
        if not USERNAME_PATTERN.fullmatch(value):
            raise ValueError("Username may only contain letters, numbers, underscores, and dashes.")
        return value

    @field_validator("email", mode="before")
    @classmethod
    def strip_email(cls, value: str) -> str:
        return validate_email(value)

    @field_validator("display_name", mode="before")
    @classmethod
    def strip_display_name(cls, value: str) -> str:
        return _strip_string(value)

    @field_validator("display_name")
    @classmethod
    def validate_display_name(cls, value: str) -> str:
        if not value:
            raise ValueError("Display name is required.")
        return value


class UserUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str | None = None
    display_name: str | None = None
    is_active: bool | None = None
    roles: list[UserRole] | None = None
    active_secondary_review_pool: bool | None = None
    weekly_rater_status_email_enabled: bool | None = None
    reason: OptionalReason = None

    @field_validator("display_name", mode="before")
    @classmethod
    def strip_optional_display_name(cls, value: str | None) -> str | None:
        return _strip_string(value)

    @field_validator("display_name")
    @classmethod
    def validate_optional_display_name(cls, value: str | None) -> str | None:
        if value is not None and not value:
            raise ValueError("Display name is required.")
        return value

    @field_validator("email", mode="before")
    @classmethod
    def strip_optional_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_email(value)

    @model_validator(mode="after")
    def reject_null_email_updates(self) -> UserUpdateRequest:
        if "email" in self.model_fields_set and self.email is None:
            raise ValueError("Email may be omitted but cannot be null.")
        return self


class UserPreferencesUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_timezone: str | None = None

    @field_validator("display_timezone", mode="before")
    @classmethod
    def strip_optional_display_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = _strip_string(value)
        return normalized or None

    @field_validator("display_timezone")
    @classmethod
    def validate_optional_display_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_timezone(value)


class PasswordResetRequest(BaseModel):
    reason: RequiredReason
    new_password: str = Field(min_length=8)


class ForgotPasswordRequest(BaseModel):
    identifier: str

    @field_validator("identifier", mode="before")
    @classmethod
    def strip_identifier(cls, value: str) -> str:
        normalized = _strip_string(value).lower()
        if not normalized:
            raise ValueError("Username or email is required.")
        return normalized


class ResetPasswordTokenValidationRequest(BaseModel):
    token: str

    @field_validator("token", mode="before")
    @classmethod
    def strip_token(cls, value: str) -> str:
        normalized = _strip_string(value)
        if not normalized:
            raise ValueError("Token is required.")
        return normalized


class ResetPasswordTokenStatus(APIModel):
    valid: bool


class ResetPasswordWithTokenRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=8)
    confirm_password: str = Field(min_length=8)

    @field_validator("token", mode="before")
    @classmethod
    def strip_token(cls, value: str) -> str:
        normalized = _strip_string(value)
        if not normalized:
            raise ValueError("Token is required.")
        return normalized

    @field_validator("confirm_password")
    @classmethod
    def validate_password_confirmation(
        cls,
        value: str,
        info,
    ) -> str:
        if value != info.data.get("new_password"):
            raise ValueError("Passwords must match.")
        return value


class UserSummary(APIModel):
    id: UUID
    username: str
    email: str
    display_name: str
    is_active: bool
    force_password_reset: bool
    roles: list[UserRole] = Field(default_factory=list)
    active_secondary_review_pool: bool = False
    weekly_rater_status_email_enabled: bool = False
    display_timezone: str | None = None
    study_timezone: str
    study_clock_available: bool = False
    study_clock_active: bool = False
    study_clock_effective_now_utc: datetime | None = None
    study_clock_real_now_utc: datetime | None = None
    session_expires_at: datetime | None = None


class ActiveRaterOption(APIModel):
    id: UUID
    username: str
    display_name: str


__all__ = [
    "ActiveRaterOption",
    "ChangePasswordRequest",
    "ForgotPasswordRequest",
    "LoginRequest",
    "UserPreferencesUpdateRequest",
    "PasswordResetRequest",
    "ResetPasswordTokenValidationRequest",
    "ResetPasswordTokenStatus",
    "ResetPasswordWithTokenRequest",
    "UserCreateRequest",
    "UserSummary",
    "UserUpdateRequest",
    "normalize_email",
]
