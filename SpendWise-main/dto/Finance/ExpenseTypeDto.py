from pydantic import BaseModel, ConfigDict
from dto.core.strict_dto import StrictInput

# DTO בסיסי (לקריאה)
class ExpenseTypeDTO(BaseModel):
    ExpenseTypeId: int
    ExpenseTypeName: str

    model_config = ConfigDict(from_attributes=True)

# DTO ליצירה/עדכון (ל־POST/PUT)
class ExpenseTypeCreateDTO(StrictInput):
    ExpenseTypeName: str