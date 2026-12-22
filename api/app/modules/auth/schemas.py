import uuid
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.core.security import validate_new_password


def _email(value: str) -> str:
    value = value.strip().lower()
    local, _, domain = value.partition("@")
    if not local or "." not in domain or " " in value or domain.startswith("."):
        raise ValueError("Enter a valid email address.")
    return value


def _new_password(value: str) -> str:
    if error := validate_new_password(value):
        raise ValueError(error)
    return value


Email = Annotated[str, Field(max_length=254), AfterValidator(_email)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Email
    password: Annotated[str, Field(min_length=1, max_length=256)]


class RegisterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Email
    password: Annotated[str, Field(max_length=256), AfterValidator(_new_password)]
    full_name: Annotated[Name, Field(max_length=120)]
    organization_name: Annotated[Name, Field(max_length=150)]


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: Annotated[Name, Field(max_length=120)]


class PasswordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: Annotated[str, Field(min_length=1, max_length=256)]
    new_password: Annotated[str, Field(max_length=256), AfterValidator(_new_password)]


class DemoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["EMPLOYEE", "ADMIN"]


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    is_demo: bool


class OrganizationOut(BaseModel):
    id: uuid.UUID
    name: str
    is_demo: bool


class MeOut(BaseModel):
    user: UserOut
    organization: OrganizationOut
