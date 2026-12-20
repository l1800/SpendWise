# dto/Finance/FinancialForecastsDto.py
from pydantic import BaseModel
from dto.core.strict_dto import StrictInput
from datetime import date
from typing import Optional

# --- DTO ליצירה ---
class FinancialForecastCreateDto(StrictInput):
    user_id: int
    category_id: int
    forecast_date: date
    forecast_count: int
    range_id: int

# --- DTO לקריאה/עדכון ---
class FinancialForecastDto(FinancialForecastCreateDto):
    forecast_id: int