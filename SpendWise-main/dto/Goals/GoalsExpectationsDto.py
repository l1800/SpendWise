from pydantic import BaseModel
from dto.core.strict_dto import StrictInput
from datetime import datetime, date

class GoalsExpectationsDto(StrictInput):
    expectation_id: int
    user_id: int
    goal_type_id: int
    goal_description: str
    goal_target_date: date
    status_id: int
    goal_created_date: datetime