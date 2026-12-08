from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints


Username = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$"),
]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class LoginRequest(RequestModel):
    username: Username
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class RevokeRequest(RequestModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class LogoutRequest(RequestModel):
    pass


class Account(BaseModel):
    id: UUID
    username: str
    displayName: str


class AccountResponse(BaseModel):
    account: Account


class Session(BaseModel):
    id: UUID
    createdAt: datetime
    lastSeenAt: datetime
    expiresAt: datetime
    userAgent: str | None
    current: bool


class SessionsResponse(BaseModel):
    items: list[Session]
