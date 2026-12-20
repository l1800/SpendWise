from pydantic import BaseModel
from dto.core.strict_dto import StrictInput
from datetime import datetime
from typing import Optional


class CategoryBaseDTO(BaseModel):
    category_name: str
    category_type_id: int
    category_description: Optional[str] = None


class CategoryCreateDTO(StrictInput, CategoryBaseDTO):
    pass


class CategoryResponseDTO(CategoryBaseDTO):
    category_id: int
    created_at: datetime

    class Config:
        from_attributes = True