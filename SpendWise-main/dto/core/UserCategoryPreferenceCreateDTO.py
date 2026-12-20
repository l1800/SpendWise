from pydantic import BaseModel
from dto.core.strict_dto import StrictInput


class UserCategoryPreferenceCreateDTO(StrictInput):
    user_id: int
    category_id: int
    importance_score: float