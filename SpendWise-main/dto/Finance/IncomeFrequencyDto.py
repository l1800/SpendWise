from pydantic import BaseModel
from dto.core.strict_dto import StrictInput


class IncomeFrequencyDTO(StrictInput):
    frequency_id: int
    frequency_name: str

    class Config:
        from_attributes = True