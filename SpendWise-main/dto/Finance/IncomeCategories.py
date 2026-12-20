from pydantic import BaseModel, ConfigDict
from dto.core.strict_dto import StrictInput


class IncomeCategoryCreateDTO(StrictInput):
    category_name: str


class IncomeCategoryResponseDTO(BaseModel):
    category_id: int
    category_name: str

    model_config = ConfigDict(from_attributes=True)