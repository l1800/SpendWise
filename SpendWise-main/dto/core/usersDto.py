from pydantic import BaseModel, EmailStr
from dto.core.strict_dto import StrictInput
from datetime import datetime


class UserBaseDTO(BaseModel):
    first_name: str
    last_name: str
    email: EmailStr


class UserCreateDTO(StrictInput, UserBaseDTO):
    password_hash: str
    family_size: int


class UserResponseDTO(UserBaseDTO):
    user_id: int
    join_date: datetime

    class Config:
        from_attributes = True
class UserUpdateDTO(StrictInput):
    first_name: str | None = None
    last_name: str | None = None
    email: EmailStr | None = None
    password_hash: str | None = None