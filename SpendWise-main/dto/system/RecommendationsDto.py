from pydantic import BaseModel
from dto.core.strict_dto import StrictInput
from datetime import date


class TextDTO(BaseModel):
    text_id: int
    the_text: str

    class Config:
        from_attributes = True


class RecommendationCreateDTO(StrictInput):
    user_id: int
    text_id: int
    recommendation_date: date


class RecommendationResponseDTO(RecommendationCreateDTO):
    recommendation_id: int

    class Config:
        from_attributes = True