from pydantic import BaseModel
from dto.core.strict_dto import StrictInput
from datetime import date
from typing import Optional

class SatisfactionSurveyCreateDTO(StrictInput):
    user_id: int
    survey_date: date
    feedback: Optional[str] = None

class SatisfactionSurveyResponseDTO(SatisfactionSurveyCreateDTO):
    survey_id: int

    class Config:
        from_attributes = True