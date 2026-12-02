"""שירות תחזית חיסכון — "מתי אגיע ליעד?"

השירות עונה על שאלה שהמערכת לא ידעה לענות עליה קודם: כמה זמן ייקח
להגיע לסכום יעד, בהינתן קצב ההפקדות בפועל ובהינתן הסכום הפנוי בתקציב.

שני מקורות לקצב ההפקדה — והם **אינם** אותו דבר:

1. קצב בפועל (actual): ממוצע ההפקדות החודשיות מתוך Savings_Transactions.
   זה מה שהמשתמש באמת מפקיד. תחזית שמבוססת עליו היא השמרנית והאמינה.

2. קצב פוטנציאלי (potential): הסכום הפנוי החודשי (הכנסות פחות הוצאות
   קבועות). זה מה שאפשר להפקיד אילו כל הסכום הפנוי הופנה לחיסכון.
   תחזית אופטימית — היא מראה את הפוטנציאל, לא את המצב בפועל.

כששני הקצבים קיימים, מוצגות שתי התחזיות זו מול זו, כדי שהמשתמש יראה
את הפער בין מה שהוא עושה לבין מה שהוא יכול לעשות.

חישוב ממוצע ההפקדות: סופרים את מספר החודשים השונים שבהם נרשמה הפקדה
חיובית, ומחלקים בהם את סך ההפקדות. לא סופרים חודשים ריקים, כי חודש שבו
לא הופקד כלל אינו "הפקדה בגובה אפס" — הוא חודש שבו היעד לא טופל.
הממוצע לפי חודשי פעילות הוא הוגן יותר ואינו מנפח את התחזית לרעה.
"""

from __future__ import annotations

import math
from datetime import date


# מגבלת חודשים סבירה לתצוגה. תחזית ארוכה מדי אינה מועילה למשתמש.
MAX_MONTHS_DISPLAY = 1200


class SavingsForecastService:
    """מחשב תחזית הגעה ליעד חיסכון."""

    def __init__(self, savings_repo, budget_service=None):
        self.repo = savings_repo
        self.budget_service = budget_service

    # ==========================================================
    # זיהוי היעד שאליו התכוון המשתמש
    # ==========================================================

    def pick_goal(
        self, goals: list, goal_name: str | None = None, target_amount: float | None = None
    ):
        """בוחר את יעד החיסכון הרלוונטי לשאלה.

        סדר העדיפויות (מהחזק לחלש):
        1. שם מפורש שהוזכר בשאלה ("לדירה") — חייב להתאים לשם כרטיס.
        2. יעד שהסכום הנקוב בשאלה מתאים לו בדיוק.
        3. יעד שהסכום הנקוב קרוב אליו (בטווח סביר) — הרוב המכריע של
           האנשים מנסח "בערך", ולכן התאמה קרובה עדיפה על כרטיס אקראי.
        4. יעד שאין לו בכלל סכום מוגדר — אפשר למלא אותו מהסכום שבשאלה.
        5. אין התאמה — מחזירים None, והמנוע יבקש הבהרה.
        """
        if not goals:
            return None

        # 1. שם מפורש
        if goal_name:
            wanted = goal_name.strip()
            for goal in goals:
                if goal.name and wanted in goal.name:
                    return goal
            for goal in goals:
                if goal.name and goal.name in wanted:
                    return goal

        # 2. התאמה מדויקת לסכום
        if target_amount:
            for goal in goals:
                if goal.target_amount and abs(goal.target_amount - target_amount) < 1:
                    return goal

        # 3. התאמה קרובה (עד 30% הפרש — "בערך 200 אלף")
        if target_amount:
            best, best_gap = None, None
            for goal in goals:
                if not goal.target_amount:
                    continue
                gap = abs(goal.target_amount - target_amount) / target_amount
                if gap <= 0.30 and (best_gap is None or gap < best_gap):
                    best, best_gap = goal, gap
            if best:
                return best

        # 4. יעד בלי סכום מוגדר — אפשר למלא מהשאלה
        if target_amount:
            for goal in goals:
                if not goal.target_amount:
                    return goal

        # 5. יעד בודד בכלל — אין ספק למה התכוון
        if len(goals) == 1:
            return goals[0]

        return None

    # ==========================================================
    # קצבים
    # ==========================================================

    def actual_monthly_rate(self, goal) -> tuple[float, int]:
        """קצב ההפקדה החודשי בפועל. מחזיר (קצב, מספר חודשי פעילות).

        ממוצע לפי חודשי פעילות ולא לפי טווח התאריכים: התיעוד של היעד
        עשוי להיות צעיר מחיי החשבון, וחלוקה במספר החודשים שעברו מאז
        היצירה הייתה מנפחת את הקצב לרעה.
        """
        transactions = self.repo.get_transactions(goal.id)
        deposits = [t for t in transactions if (t.amount or 0) > 0]
        if not deposits:
            return 0.0, 0

        total = sum(t.amount for t in deposits)
        months = {t.date.strftime("%Y-%m") for t in deposits if t.date}
        month_count = max(len(months), 1)
        return total / month_count, month_count

    def potential_monthly_rate(self, user_id: int, year: int, month: int) -> float:
        """הקצב הפוטנציאלי — הסכום הפנוי החודשי מהתקציב.

        מחזיר 0.0 אם אין שירות תקציב או שאין נתונים. אין כאן ניחוש:
        אם אין לנו את המספר האמיתי, לא ממציאים קצב.
        """
        if not self.budget_service:
            return 0.0
        try:
            net = self.budget_service.calculate_net_budget(user_id, year, month)
        except Exception:  # noqa: BLE001 — אין נתוני תקציב ⇒ אין קצב פוטנציאלי
            return 0.0
        return max(float(net.get("net_budget", 0) or 0), 0.0)

    # ==========================================================
    # חישוב התחזית
    # ==========================================================

    @staticmethod
    def months_to_target(balance: float, target: float, rate: float) -> int | None:
        """מספר החודשים עד ליעד. None אם אין קצב או שהיעד כבר הושג.

        החישוב הוא כליל: מה שנשאר להשלים חלקי הקצב החודשי, מעוגל כלפי
        מעלה. עיגול כלפי מטה היה מציג "0 חודשים" כשעדיין חסר סכום.
        """
        if target <= 0:
            return None
        if balance >= target:
            return 0
        if rate <= 0:
            return None
        remaining = target - balance
        months = math.ceil(remaining / rate)
        return min(months, MAX_MONTHS_DISPLAY)

    @staticmethod
    def add_months(year: int, month: int, count: int) -> tuple[int, int]:
        """מוסיף חודשים לתאריך — לתצוגת 'נגיע בערך ב...'."""
        total = (year * 12 + (month - 1)) + count
        return total // 12, total % 12 + 1
