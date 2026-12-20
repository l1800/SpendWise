from pydantic import BaseModel
from dto.core.strict_dto import StrictInput
from datetime import date


class ForecastRangeDTO(StrictInput):
    range_name: str

    class Config:
        from_attributes = True


class FinancialForecastCreateDTO(BaseModel):
    user_id: int
    category_id: int
    forecast_date: date
    count: int
    range_id: int


class FinancialForecastResponseDTO(FinancialForecastCreateDTO):
    forecast_id: int

    class Config:
        from_attributes = True