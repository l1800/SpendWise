from pydantic import BaseModel
from dto.core.strict_dto import StrictInput
from datetime import datetime
from decimal import Decimal


class HolidayCategorySummaryCreateDTO(StrictInput):
    user_id: int
    category_id: int
    change_ratio: Decimal


class HolidayCategorySummaryResponseDTO(HolidayCategorySummaryCreateDTO):
    summary_id: int
    last_calculated: datetime

    class Config:
        from_attributes = True