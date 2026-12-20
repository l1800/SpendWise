from pydantic import BaseModel
from dto.core.strict_dto import StrictInput


class GoalStatusDTO(StrictInput):
    status_id: int
    status_name: str

    class Config:
        from_attributes = True