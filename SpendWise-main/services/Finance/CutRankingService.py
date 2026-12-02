from models.core.Users import User


class CutRankingService:
    """
    פונקציה #9 — דירוג קטגוריות לקיצוץ.
    מחזיר רק אחוזים, בלי סכומים.
    """

    def __init__(self, budget_service, preference_repo, standard_repo, analysis_service):
        self.budget_service = budget_service
        self.preference_repo = preference_repo
        self.standard_repo = standard_repo
        self.analysis_service = analysis_service

    def rank_categories(self, user_id, year, month):
        # שלב 1: משיכת הוצאות לפי קטגוריות (פונקציה #2 שלך)
        expenses_data = self.budget_service.get_monthly_expenses_by_category(user_id, year, month)
        categories = expenses_data.get("categories", [])

        if not categories:
            return {"ranking": [], "total_expenses": 0}

        # שלב 2: העדפות משתמש
        # הסולם הקנוני במערכת הוא 0–100 (ראו UserCategoryPreference).
        # לצורך חישוב הציון מנרמלים אותו כאן פעם אחת ל-0–1,
        # ובפלט מחזירים את הסולם הקנוני 0–100.
        prefs = self.preference_repo.get_by_user(user_id)
        pref_map = {}
        for p in prefs:
            score = float(p.importance_score or 0)
            # טווח 0–1 (משקל) מומר לאחוזים; מעל זה נחשב כבר אחוז
            if score <= 1:
                score = score * 100
            score = max(0.0, min(100.0, score))
            pref_map[p.category_id] = score / 100

        # שלב 3: סטנדרטים (is_fixed_cost)
        standards = self.standard_repo.get_all()
        std_map = {
            s.category_id: {
                "is_essential": s.is_essential,
                "is_fixed_cost": s.is_fixed_cost,
                "max_cut_percent": s.max_cut_percent,
                "amount_per_person": float(s.amount_per_person or 0),
            }
            for s in standards
        }

        # תקרת התשלום החייב לפי נפשות. בלי זה, הוצאה חיונית נקצצת מול
        # ההוצאה בפועל, והתשלום החייב עצמו נחשב "חריגה" שמקצצים ממנה.
        family_size = self._family_size(user_id)

        # שלב 4: מגמות (פונקציה #5 שלך)
        analysis = self.analysis_service.calculate_category_analysis(user_id, year, month)
        analysis_map = {
            c["category_id"]: c.get("long_term_change_percent", 0)
            for c in analysis.get("categories", [])
        }

        # שלב 5: חישוב total
        total = sum(c["total_amount"] for c in categories)

        # שלב 6: ציון לכל קטגוריה
        ranked = []
        for c in categories:
            cid = c["category_id"]
            amount = c["total_amount"]

            std = std_map.get(cid, {})
            is_essential = std.get("is_essential", c.get("is_essential", False))
            is_fixed = std.get("is_fixed_cost", False)

            # מרכיב 1: אי-חיוניות (35%)
            if is_essential:
                non_ess = 0.0
            else:
                non_ess = 1.0
            if is_fixed and not is_essential:
                non_ess *= 0.5

            # מרכיב 2: חשיבות נמוכה למשתמש (20%)
            importance = pref_map.get(cid, 0.5)
            low_imp = 1.0 - importance

            # מרכיב 3: משקל בתקציב (25%)
            weight = amount / total if total > 0 else 0

            # מרכיב 4: מגמה (20%)
            lt = analysis_map.get(cid, 0)
            if lt > 10:
                trend = 1.0
            elif lt > 0:
                trend = 0.5
            elif lt < -5:
                trend = 0.0
            else:
                trend = 0.3

            # ציון סופי
            score = non_ess * 0.35 + low_imp * 0.20 + weight * 0.25 + trend * 0.20

            # אחוז קיצוץ (רק אחוז!)
            # הוצאה קבועה (שכר דירה, הלוואה) אינה ניתנת לקיצוץ בכלל —
            # אם היא גדולה מן המסגרת, המסגרת היא שגדלה, ולא הקטגוריה שקטנה
            if is_fixed:
                pct = 0
            elif is_essential:
                # חיוני-גמיש נקצץ רק מן הפער שבין ההוצאה לפועל לתקרה
                # לפי נפשות. בתוך התקרה אין מה לקצץ — גם אם הציון גבוה;
                # מעליה, הקיצוץ חל על הפער בלבד (ראו standard_ceiling_ratio).
                if self._essential_has_room(amount, std, family_size):
                    pct = 5 if score > 0.4 else (3 if score > 0.2 else 0)
                else:
                    pct = 0
            else:
                if score > 0.7:
                    pct = 30
                elif score > 0.4:
                    pct = 20
                elif score > 0.2:
                    pct = 10
                else:
                    pct = 0

            max_pct = 0 if is_fixed else std.get("max_cut_percent", 100)
            pct = min(pct, max_pct)

            # הסבר
            reasons = []
            if is_fixed:
                reasons.append("הוצאה קבועה — מוגנת מקיצוץ")
            elif is_essential:
                reasons.append("חיוני — מוגבל")
            if not is_essential:
                reasons.append("לא חיוני")
            if weight > 0.2:
                reasons.append("חלק גדול מהתקציב")
            if lt > 10:
                reasons.append("במגמת עלייה")
            elif lt < -5:
                reasons.append("במגמת ירידה")

            ranked.append({
                "category_id": cid,
                "category_name": c["category_name"],
                "is_essential": is_essential,
                "is_fixed_cost": is_fixed,
                "cut_score": round(score, 3),
                "recommended_cut_pct": pct,
                # עד כמה מן ההוצאה החיונית אפשר לקצץ (0–1): היחס בין
                # הפער מעל התקרה לבין ההוצאה. 1 = הכל ניתן. None = בלי תקרה.
                "standard_ceiling_ratio": (
                    self._essential_ceiling_ratio(amount, std, family_size)
                    if is_essential and not is_fixed else None
                ),
                "max_pct": max_pct,
                "importance_score": round(pref_map.get(cid, 0.5) * 100, 1),
                "current_amount": amount,  # 🔥 זה מה שחסר לך
                "reason": " | ".join(reasons),
            })

        ranked.sort(key=lambda x: x["cut_score"], reverse=True)

        return {"ranking": ranked, "total_expenses": total}

    # ==========================================
    # עזר — תקרת הוצאה חיונית
    # ==========================================
    def _family_size(self, user_id):
        """מספר נפשות במשק הבית. 1 כשאין דרך לקרוא את המשתמש."""
        session = getattr(self.standard_repo, "session", None)
        if session is None:
            return 1
        try:
            return int(session.query(User.family_size)
                       .filter(User.user_id == user_id).scalar() or 1)
        except Exception:  # noqa: BLE001 — תקרה חסרה עדיפה על תקלה
            return 1

    @staticmethod
    def _essential_ceiling(std, family_size):
        """התקרה החיונית החודשית, או None כשאין סטנדרט לקטגוריה."""
        if not std:
            return None
        per_person = float(std.get("amount_per_person") or 0)
        if per_person <= 0:
            return None
        return per_person * max(1, family_size)

    def _essential_ceiling_ratio(self, amount, std, family_size):
        ceiling = self._essential_ceiling(std, family_size)
        if ceiling is None or amount <= 0:
            return None
        return round(max(0.0, (amount - ceiling) / amount), 4)

    def _essential_has_room(self, amount, std, family_size):
        ratio = self._essential_ceiling_ratio(amount, std, family_size)
        # בלי תקרה — מתנהגים כמו קודם: לחיוני יש מקום לקיצוץ מינורי.
        return ratio is None or ratio > 0