from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated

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


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user_id: UUID
    store_id: UUID
    role: str
