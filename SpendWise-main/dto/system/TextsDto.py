"""אובייקטי העברה לטקסטים מערכתיים (Texts) ולסוגי קטגוריה."""
from typing import Optional

from pydantic import BaseModel
from dto.core.strict_dto import StrictInput


class TextsCreateDto(BaseModel):
    the_text: str


class TextsResponseDto(BaseModel):
    text_id: Optional[int] = None
    the_text: str


class CategoryTypeDTO(StrictInput):
    category_type_id: int
    category_type_name: str

    class Config:
        from_attributes = True
