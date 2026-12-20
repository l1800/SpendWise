from pydantic import BaseModel
from dto.core.strict_dto import StrictInput
from datetime import date

class GoalDetailsDto(StrictInput):
    detail_id: int
    goal_id: int
    goal_type_id: int
    goal_description: str
    goal_target_date: date
    status_id: int