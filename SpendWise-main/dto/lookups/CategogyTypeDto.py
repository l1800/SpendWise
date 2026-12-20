from pydantic import BaseModel
from dto.core.strict_dto import StrictInput


class CategoryTypeDTO(StrictInput):
    category_type_id: int
    category_type_name: str

    class Config:
        from_attributes = True