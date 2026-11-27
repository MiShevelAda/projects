"""Request bodies."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=256)
    invite_code: str = Field(min_length=1, max_length=64)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class PasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=10, max_length=256)


class ConsentIn(BaseModel):
    informed: bool = False
    external_party: bool = False
    terms: bool = False


class CallIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    language: Literal["auto", "en", "de"] = "auto"
    consent: ConsentIn | None = None


class CounterpartIn(BaseModel):
    speaker: str = Field(min_length=1, max_length=16)


class FeedbackIn(BaseModel):
    moment_id: str = Field(min_length=1, max_length=64)
    rating: Literal["yes", "no", "unsure"]
    comment: str | None = Field(default=None, max_length=500)


class CallFeedbackIn(BaseModel):
    call_id: str = Field(min_length=1, max_length=64)
    useful: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=500)


class SettingsIn(BaseModel):
    retention_days: Literal[7, 30, 90]
    language: Literal["en", "de"]


class InviteIn(BaseModel):
    max_uses: int = Field(default=1, ge=1, le=1000)
    expires_days: int = Field(default=14, ge=1, le=365)
