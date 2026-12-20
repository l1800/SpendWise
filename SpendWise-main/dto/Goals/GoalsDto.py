from pydantic import BaseModel
from dto.core.strict_dto import StrictInput
from datetime import datetime, date


class GoalCreateDTO(StrictInput):
    user_id: int
    goal_created_date: datetime


class GoalResponseDTO(GoalCreateDTO):
    goal_id: int
    user_id: int
    goal_created_date: datetime

    class Config:
        from_attributes = True