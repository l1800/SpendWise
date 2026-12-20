from pydantic import BaseModel
from dto.core.strict_dto import StrictInput

class GoalTypesDto(StrictInput):
    goal_type_id: int
    goal_type_name: str