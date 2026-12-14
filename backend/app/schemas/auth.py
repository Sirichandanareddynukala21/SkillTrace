"""Request and response models for authentication."""
import re
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class LoginIn(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        value = value.strip().lower()
        if not _EMAIL.match(value):
            raise ValueError("Enter a valid email address, like name@example.com.")
        return value


class RegisterIn(LoginIn):
    name: str
    # Admin accounts are created by the seed script, never by public sign-up.
    role: Literal["candidate", "evaluator"]

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Enter your name.")
        return value

    @field_validator("password")
    @classmethod
    def _password(cls, value: str) -> str:
        if len(value) < 8:
            raise ValueError("Use a password with at least 8 characters.")
        return value


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    email: str
    role: str
    github_username: str | None


class TokenOut(BaseModel):
    access_token: str
    user: UserOut
