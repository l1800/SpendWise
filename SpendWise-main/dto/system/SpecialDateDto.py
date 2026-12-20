from pydantic import BaseModel
from dto.core.strict_dto import StrictInput
from datetime import date

class SpecialDateCreateDTO(StrictInput):
    holiday_name: str
    start_date: date
    end_date: date

class SpecialDateResponseDTO(SpecialDateCreateDTO):
    type_id: int

    class Config:
        from_attributes = True