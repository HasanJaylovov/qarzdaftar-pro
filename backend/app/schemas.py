from uuid import UUID
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Phone = Annotated[str, StringConstraints(strip_whitespace=True, min_length=7, max_length=24)]


class OwnerRegister(BaseModel):
    phone: Phone
    full_name: str = Field(min_length=2, max_length=160)
    store_name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=10, max_length=128)


class LoginRequest(BaseModel):
    phone: Phone
    password: str = Field(min_length=1, max_length=128)
    store_id: UUID | None = None


class StoreChoice(BaseModel):
    store_id: UUID
    store_name: str
    role: str


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=4096)


class AuthResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_expires_in: int
    user_id: UUID
    store_id: UUID
    role: str


class MemberCreate(BaseModel):
    phone: Phone
    full_name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=10, max_length=128)
    role: str = Field(pattern="^(manager|cashier|employee)$")
    permissions: dict[str, bool] = Field(default_factory=dict)


class MemberRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    user_id: UUID
    full_name: str
    phone: str
    role: str
    is_blocked: bool
    permissions: str


class MemberBlockUpdate(BaseModel):
    is_blocked: bool


class MemberPermissionsUpdate(BaseModel):
    permissions: dict[str, bool]
