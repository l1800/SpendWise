"""בסיס ל-DTO של קלט: דוחה מפתחות שאינם מוגדרים.

בלי הדחייה, גוף JSON יכול להעביר שדות שהקודרו לא התכוון לקבל —
`role`, `user_id`, `password_hash` וסטטוסים פנימיים. קונסטרוקטור
מרשים להם להיכנס בשקט, וכל שדה כזה הוא הזדמנות לעקיפת הרשאה.
כל DTO שמייצג קלט מבקש יורש מ-StrictInput.
"""
from pydantic import BaseModel, ConfigDict


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
