from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ProfileSection(BaseModel):
    key: str
    title: str
    endpoint: str
    description: str


class SignUpRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)
    role: Literal["LESSOR", "LESSEE"] = "LESSEE"


class SignInRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: EmailStr
    role: Literal["LESSOR", "LESSEE"]


class ProfileResponse(BaseModel):
    id: int
    name: str
    email: EmailStr
    role: Literal["LESSOR", "LESSEE"]
    role_label: str
    sections: list[ProfileSection]


class ListingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    photo_url: str
    title: str
    category: str
    price: Decimal
    description: str | None = None
    owner_id: int
    owner_name: str
    show_rent_button: bool = False
    rent_button_disabled: bool = True


class ListingCreateResponse(BaseModel):
    message: str
    redirect_to: str = "/"
    listing: ListingResponse