"""נתיב העוזר החכם — מקבל שאלה, מסווג כוונה, ומחזיר תשובה ממוקדת.

הזרימה:
1. מקבל את הודעת המשתמש.
2. שולח למנוע הזיהוי (classify) לקבלת כוונה ומידת ביטחון.
3. לפי הכוונה:
   • הסבר מושגי — מחזיר את התשובה ממאגר הידע.
   • שאילתת נתון — שולף מהשרותים הקיימים את המספרים האמיתיים.
   • אי-ודאות — מחזיר בקשת הבהרה עם אפשרויות.
"""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from db_connection import SessionLocal
from models.core.Categories import Category
from models.core.SavingsGoal import SavingsGoal

from services.system import AssistantEngine as engine
from services.system.AssistantKnowledgeService import suggested_questions

from services.Finance.budget_service import BudgetService
from services.Finance.CutRankingService import CutRankingService
from services.Finance.FinancialStressService import FinancialStressService
from services.Finance.BehaviorStressService import BehaviorStressService
from services.Finance.FinancialHealthService import FinancialHealthService
from services.system.MonthlyExpensesSummary import MonthlyExpensesSummaryService
from services.core.SavingsGoalService import SavingsGoalService
from services.system.SavingsForecastService import SavingsForecastService

from repositories.Finance.BudgetRepository import BudgetRepository
from repositories.Finance.FinancialRepository import FinancialRepository
from repositories.core.UserCategoryPreferenceRepository import UserCategoryPreferenceRepository
from repositories.core.CategoryStandard import CategoryStandardRepository
from repositories.core.SavingsGoalRepository import SavingsGoalRepository
from repositories.system.MonthlyExpensesSummary import MonthlyExpensesSummaryRepository
from repositories.system.EarlyWarningAlert import EarlyWarningAlertRepository

assistant_bp = Blueprint("assistant", __name__, url_prefix="/assistant")


MAX_MESSAGE_LENGTH = 500


# ==========================================================
# הנתיב הראשי
# ==========================================================

@assistant_bp.route("/ask", methods=["POST"])
def ask():
    payload = request.get_json(silent=True) or {}
    message = (payload.get("message") or "").strip()

    if not message:
        return jsonify({"error": "לא נשלחה שאלה"}), 400
    if len(message) > MAX_MESSAGE_LENGTH:
        return jsonify({"error": "השאלה ארוכה מדי"}), 400

    user = g.current_user

    session = SessionLocal()
    try:
        known_categories = _category_list(session, user.user_id)
        known_goals = _goal_name_list(session, user.user_id)
        decision = engine.classify(message, known_categories, known_goals)
        if decision["kind"] == "explain":
            answer = engine.explain_answer(decision["topic_id"])
            kind = "explain"

        elif decision["kind"] == "data":
            answer, kind = _answer_data(decision, user, session)

        else:  # clarify
            answer = engine.clarify_answer(decision, known_categories)
            kind = "clarify"

        return jsonify({
            "kind": kind,
            "answer": answer,
            "confidence": decision.get("confidence", 0.0),
            "suggestions": suggested_questions(),
        }), 200

    except Exception:  # noqa: BLE001 — מחזירים שגיאה ידידותית למשתמש
        session.rollback()
        # פרטי השגיאה נכתבים ללוג של השרת בלבד. הטקסט של חריגה עלול לכלול
        # שמות טבלאות ועמודות — ואין סיבה לחשוף את מבנה המסד למשתמש.
        current_app.logger.exception("שגיאה בעוזר החכם")
        return jsonify({
            "kind": "error",
            "answer": "משהו השתבש בשליפת הנתונים. אפשר לנסות שוב?",
        }), 500

    finally:
        session.close()


# ==========================================================
# שליפת נתונים לפי סוג הכוונה
# ==========================================================

def _answer_data(decision: dict, user, session) -> tuple[str, str]:
    intent_id = decision["intent_id"]
    scope = decision["scope"]
    user_id = user.user_id
    year, month = engine.resolve_period(scope)

    # "השנה האחרונה" משתרעת על שנים עשר חודשים, ולא על חודש אחד.
    # סוכמים את החודשים דרך אותו שירות חודשי, ולכן מוצג ממוצע חודשי
    # לצד הסכום הכולל — אחרת "הוצאנו 120,000 ש"ח" נשמע כמו חודש אחד.
    if scope == "last_year":
        return _last_year_summary(session, user_id, intent_id, decision), "data"

    if intent_id == "data_net_budget":
        return _net_budget(session, user_id, year, month), "data"

    if intent_id == "data_income_total":
        return _income_total(session, user_id, year, month), "data"

    if intent_id == "data_expenses_by_category":
        return _expenses_by_category(
            session, user_id, year, month, decision.get("category_hint")
        ), "data"

    if intent_id == "data_overview":
        return _overview(session, user_id, year, month), "data"

    if intent_id == "data_stress":
        return _stress(session, user_id, year, month), "data"

    if intent_id == "data_alerts":
        return _alerts(session, user_id, year, month), "data"

    if intent_id == "data_savings":
        return _savings(session, user_id), "data"

    if intent_id == "data_savings_forecast":
        return _savings_forecast(
            session,
            user_id,
            decision.get("goal_name"),
            decision.get("amount"),
            year,
            month,
        ), "data"

    if intent_id == "data_standard_budget":
        return _standard_budget(session, user), "data"

    if intent_id == "data_cut_ranking":
        return _cut_ranking(session, user_id, year, month), "data"

    return engine.clarify_answer({"alternatives": []}), "clarify"


# סוגי נתון שהם תמצית של חודש אחד (מצב, לחץ, התראות, דירוג לקיצוץ).
# עליהם "השנה האחרונה" אינה תשובה, ולכן מסבירים שהוטו לתקופה חודשית.
_MONTH_ONLY_INTENTS = {
    "data_overview", "data_stress", "data_alerts", "data_cut_ranking", "data_net_budget",
}


def _last_year_summary(
    session, user_id: int, intent_id: str, decision: dict
) -> str:
    """תשובה על שאלה שמשתרעת על שנה שלמה — שנים עשר חודשים אחורה.

    מחברים את החודשים דרך השירות החודשי, כי אין שרות שנתי. עבור הוצאות
    והכנסות זה מדויק; עבור נתון חודשי-במהותו מחזירים תשובה חודשית עם
    הסבר מפורש, כדי לא להציג מספר חסר משמעות.
    """
    scope = "last_year"
    months = engine.period_months(scope)
    label = f"{engine.month_label(months[0][0], months[0][1])} עד {engine.month_label(months[-1][0], months[-1][1])}"

    if intent_id in _MONTH_ONLY_INTENTS:
        year, month = engine.resolve_period("current")
        answer, _kind = _answer_data({**decision, "scope": "current"}, g.current_user, session)
        return (
            f"נתון זה מתאר חודש בודד — הנה המצב של {engine.month_label(year, month)}:\n\n"
            + answer
        )

    if intent_id == "data_income_total":
        service = BudgetService(BudgetRepository(session))
        total = sum(
            (service.calculate_net_budget(user_id, year, month).get("total_income") or 0)
            for year, month in months
        )
        return (
            f"**סך ההכנסות — {label}**\n\n"
            f"• סה\"כ הכנסות: {engine.money(total)}\n"
            f"• בממוצע לחודש: {engine.money(total / len(months))}"
        )

    # ברירת מחדל — הוצאות לפי קטגוריה (וכוונות נתון אחרות שנענות בחודשיים)
    service = BudgetService(BudgetRepository(session))
    per_category: dict[str, float] = {}
    essential = non_essential = 0.0
    for year, month in months:
        result = service.get_monthly_expenses_by_category(user_id, year, month)
        for item in result.get("categories", []):
            name = item.get("category_name", "ללא שם")
            per_category[name] = per_category.get(name, 0.0) + (item.get("total_amount") or 0)
        essential += result.get("essential_total") or 0
        non_essential += result.get("non_essential_total") or 0

    total = sum(per_category.values())
    hint = decision.get("category_hint")
    if hint:
        matched = [
            (name, amount) for name, amount in per_category.items()
            if engine.normalize(name) == engine.normalize(hint)
        ]
        if matched:
            name, amount = matched[0]
            return (
                f"**{name} — {label}**\n\n"
                f"• הוצאות בשנה: {engine.money(amount)}\n"
                f"• בממוצע לחודש: {engine.money(amount / len(months))}"
            )
        return (
            f"ב{label} לא נרשמו הוצאות בקטגוריית {hint}.\n"
            "אפשר לשאול על קטגוריה אחרת או על סך ההוצאות."
        )

    rows = "\n".join(
        f"• {name}: {engine.money(amount)}"
        for name, amount in sorted(per_category.items(), key=lambda pair: pair[1], reverse=True)[:10]
    )
    return (
        f"**ההוצאות שלך — {label}**\n\n"
        f"{rows}\n\n"
        f"• סה\"כ הוצאות: {engine.money(total)}\n"
        f"• בממוצע לחודש: {engine.money(total / len(months))}\n"
        f"• חיוניות: {engine.money(essential)} · שאינן חיוניות: {engine.money(non_essential)}"
    )


def _net_budget(session, user_id: int, year: int, month: int) -> str:
    service = BudgetService(BudgetRepository(session))
    result = service.calculate_net_budget(user_id, year, month)

    income = result.get("total_income", 0) or 0
    fixed = result.get("fixed_costs", 0) or 0
    net = result.get("net_budget", 0) or 0

    return (
        f"**התקציב הנטו — {engine.month_label(year, month)}**\n\n"
        f"• סה\"כ הכנסות: {engine.money(income)}\n"
        f"• הוצאות קבועות: {engine.money(fixed)}\n"
        f"• **נשאר פנוי: {engine.money(net)}**\n\n"
        "הסכום הפנוי הוא מה שיש לך לתכנן את ההוצאות הגמישות של החודש."
    )


def _income_total(session, user_id: int, year: int, month: int) -> str:
    """מציג את סך ההכנסות של התקופה."""
    service = BudgetService(BudgetRepository(session))
    result = service.calculate_net_budget(user_id, year, month)

    income = result.get("total_income", 0) or 0
    if not income:
        return (
            f"לא נמצאו הכנסות רשומות ל{engine.month_label(year, month)}.\n"
            "אפשר להוסיף הכנסה במסך 'הכנסות' ואז לחזור ולשאול."
        )

    fixed = result.get("fixed_costs", 0) or 0
    net = result.get("net_budget", 0) or 0

    return (
        f"**סך ההכנסות — {engine.month_label(year, month)}**\n\n"
        f"• סה\"כ הכנסות: {engine.money(income)}\n"
        f"• הוצאות קבועות: {engine.money(fixed)}\n"
        f"• נשאר פנוי: {engine.money(net)}"
    )


def _expenses_by_category(
    session, user_id: int, year: int, month: int, category_hint: str | None = None
) -> str:
    service = BudgetService(BudgetRepository(session))
    result = service.get_monthly_expenses_by_category(user_id, year, month)

    categories = result.get("categories", [])
    if not categories:
        return (
            f"לא נמצאו הוצאות רשומות ל{engine.month_label(year, month)}.\n"
            "אפשר להוסיף הוצאות במסך 'הוצאות ותנועות' ואז לחזור ולשאול."
        )

    # מדרגים מהגבוה לנמוך ומציגים את העשר המובילות
    categories = sorted(categories, key=lambda c: c.get("total_amount", 0), reverse=True)

    # המשתמש נקב בשם קטגוריה — עונים רק עליה, ולא על כל ההוצאות.
    if category_hint:
        target = engine.normalize(category_hint)
        matched = [
            c for c in categories
            if engine.normalize(c.get("category_name", "")) == target
        ]
        if not matched:
            return (
                f"בחודש {engine.month_label(year, month)} לא נרשמו הוצאות "
                f"בקטגוריית {category_hint}.\n"
                "אפשר לשאול על קטגוריה אחרת או על סך ההוצאות החודשיות."
            )

        item = matched[0]
        amount = item.get("total_amount", 0) or 0
        share = (amount / sum(c.get("total_amount", 0) or 0 for c in categories) * 100) \
            if sum(c.get("total_amount", 0) or 0 for c in categories) else 0

        return (
            f"**{category_hint} — {engine.month_label(year, month)}**\n\n"
            f"• הוצאת בקטגוריה זו: {engine.money(amount)}\n"
            f"• חלק מההוצאות החודשיות: {share:.0f}%"
        )
    rows = "\n".join(
        f"• {c.get('category_name', 'ללא שם')}: {engine.money(c.get('total_amount', 0))}"
        for c in categories[:10]
    )
    extra = len(categories) - 10
    tail = f"\n(ועוד {extra} קטגוריות)" if extra > 0 else ""

    essential = result.get("essential_total", 0) or 0
    non_essential = result.get("non_essential_total", 0) or 0

    return (
        f"**ההוצאות שלך — {engine.month_label(year, month)}**\n\n"
        f"{rows}{tail}\n\n"
        f"• הוצאות חיוניות: {engine.money(essential)}\n"
        f"• הוצאות שאינן חיוניות: {engine.money(non_essential)}"
    )


def _overview(session, user_id: int, year: int, month: int) -> str:
    """תמונת מצב מרוכזת — הכנסות, הוצאות, ציון לחץ והתראות בשורה אחת.

    שאלה כללית כמו "מה המצב שלי?" אינה שאלה על נתון בודד, ולכן עונים
    עליה בשלוש שורות שנותנות את התמונה השלמה, עם הפניה לשאלה ממוקדת
    להמשך. זה מונע את התחושה שהמערכת עונה על משהו אחר ממה שנשאל.
    """
    budget_service = BudgetService(BudgetRepository(session))
    net = budget_service.calculate_net_budget(user_id, year, month)
    expenses = budget_service.get_monthly_expenses_by_category(user_id, year, month)

    income = net.get("total_income", 0) or 0
    fixed = net.get("fixed_costs", 0) or 0
    free = net.get("net_budget", 0) or 0

    spent = sum(c.get("total_amount", 0) or 0 for c in expenses.get("categories", []))

    # ההוצאות הקבועות (שכירות, הלוואות) כבר הופחתו מההכנסות בחישוב
    # התקציב הפנוי. לכן אי אפשר להשוות אותן שוב מולו — זה ספירה כפולה
    # שמנפחת את האחוז ומציג תמונה קודרת מדי. משווים רק את ההוצאות
    # הגמישות מול הסכום הפנוי, וזו ההשוואה הנכונה.
    flexible = max(spent - fixed, 0)
    used_pct = (flexible / free * 100) if free else 0

    score = _stress_score(session, user_id, year, month)

    alerts = EarlyWarningAlertRepository(session).get_all_alerts_for_month(
        user_id, year, month
    )
    active_count = sum(
        1 for a in alerts if (getattr(a, "status", "") or "").upper() == "ACTIVE"
    )

    alert_line = (
        f"{active_count} התראות פעילות — שווה לעבור עליהן"
        if active_count
        else "אין התראות פעילות 👍"
    )

    # פרשנות האחוז — מספר בלבד ("185%") מלחיץ ולא מלמד. מוסיפים שורה
    # שאומרת מה המשמעות בפועל ומה כדאי לעשות.
    if free and flexible > free:
        gap = flexible - free
        verdict = (
            f"ההוצאות הגמישות חורגות מהסכום הפנוי ב-{engine.money(gap)}. "
            "כדאי לעבור על דירוג הקיצוץ ולבחור מאיפה לצמצם."
        )
    elif used_pct >= 80:
        verdict = "ההוצאות קרובות לתקרת הסכום הפנוי — כדאי לעקוב בהמשך החודש."
    else:
        verdict = "ההוצאות בטווח סביר ביחס לסכום הפנוי."

    return (
        f"**תמונת מצב — {engine.month_label(year, month)}**\n\n"
        f"• הכנסות החודש: {engine.money(income)}\n"
        f"• הוצאות קבועות: {engine.money(fixed)}\n"
        f"• נשאר פנוי: **{engine.money(free)}**\n"
        f"• הוצאות גמישות עד כה: {engine.money(flexible)} "
        f"({used_pct:.0f}% מהסכום הפנוי)\n"
        f"• סה\"כ הוצאות החודש: {engine.money(spent)}\n"
        f"• ציון לחץ פיננסי: {score} מתוך 100\n"
        f"• {alert_line}\n\n"
        f"{verdict}\n\n"
        "רוצה לפרט? אפשר לשאול על קטגוריה מסוימת, לבקש מאיפה לקצץ, "
        "או לראות את הפירוט המלא של ההוצאות."
    )


def _stress_score(session, user_id: int, year: int, month: int) -> int:
    """ציון הלחץ הפיננסי בלבד — לשימוש חוזר בתמונת המצב."""
    financial_repo = FinancialRepository(session)
    monthly_service = MonthlyExpensesSummaryService(MonthlyExpensesSummaryRepository(session))
    service = FinancialHealthService(
        FinancialStressService(financial_repo, monthly_service),
        BehaviorStressService(financial_repo, monthly_service),
        financial_repo,
    )
    result = service.calculate_financial_score(user_id, year, month)
    return round(result.get("ציון", result.get("score", 0)) or 0)


def _stress(session, user_id: int, year: int, month: int) -> str:
    financial_repo = FinancialRepository(session)
    monthly_service = MonthlyExpensesSummaryService(MonthlyExpensesSummaryRepository(session))
    service = FinancialHealthService(
        FinancialStressService(financial_repo, monthly_service),
        BehaviorStressService(financial_repo, monthly_service),
        financial_repo,
    )
    result = service.calculate_financial_score(user_id, year, month)

    score = result.get("ציון", result.get("score", 0))
    status = result.get("status", "")
    explanation = result.get("explanation") or result.get("smart_explanation") or ""

    return (
        f"**ציון הלחץ הפיננסי — {engine.month_label(year, month)}**\n\n"
        f"הציון שלך: **{round(score)} מתוך 100** ({status})\n\n"
        f"{explanation}"
    ).strip()


def _alerts(session, user_id: int, year: int, month: int) -> str:
    repo = EarlyWarningAlertRepository(session)
    alerts = repo.get_all_alerts_for_month(user_id, year, month)

    active = [a for a in alerts if (getattr(a, "status", "") or "").upper() == "ACTIVE"]
    if not active:
        return (
            f"אין התראות פעילות ל{engine.month_label(year, month)}. "
            "ההוצאות בשליטה 👍"
        )

    severity_he = {"HIGH": "גבוהה", "MEDIUM": "בינונית", "LOW": "נמוכה"}
    lines = "\n".join(
        f"• [{severity_he.get((a.severity or '').upper(), a.severity)}] {a.title}"
        for a in active[:8]
    )
    extra = len(active) - 8
    tail = f"\n(ועוד {extra} התראות)" if extra > 0 else ""

    return (
        f"**התראות פעילות — {engine.month_label(year, month)}**\n\n"
        f"{lines}{tail}"
    )


def _savings(session, user_id: int) -> str:
    service = SavingsGoalService(SavingsGoalRepository(session))
    goals = service.get_by_user(user_id)

    if not goals:
        return (
            "עדיין לא הגדרת יעדי חיסכון.\n"
            "אפשר ליצור יעד במסך 'יעדים וחיסכון' ואז לשאול שוב כמה נצבר."
        )

    lines = "\n".join(
        f"• {g.name}: {engine.money(g.current_balance or 0)}"
        + (f" (מתוך יעד {engine.money(g.target_amount)})" if g.target_amount else "")
        for g in goals
    )
    total = sum((g.current_balance or 0) for g in goals)

    return (
        "**החיסכון שלך**\n\n"
        f"{lines}\n\n"
        f"**סה\"כ נצבר: {engine.money(total)}**"
    )


def _savings_forecast(
    session,
    user_id: int,
    goal_name: str | None,
    amount: float | None,
    year: int,
    month: int,
) -> str:
    """עונה על "מתי אגיע ליעד?" — בשתי תחזיות זו מול זו.

    התחזית בפועל מבוססת על קצב ההפקדות שהמשתמש באמת ביצע; התחזית
    הפוטנציאלית על הסכום הפנוי בתקציב. הפער בין השתיים הוא המסר המרכזי:
    הוא מראה למשתמש כמה מהר יותר הוא יגיע אם יפנה את הסכום הפנוי ליעד.
    """
    repo = SavingsGoalRepository(session)
    service = SavingsForecastService(repo, BudgetService(BudgetRepository(session)))

    goals = SavingsGoalService(repo).get_by_user(user_id)
    if not goals:
        return (
            "עדיין לא הגדרת יעדי חיסכון, ולכן אין לי ממה לחשב תחזית.\n"
            "אפשר ליצור יעד במסך 'יעדים וחיסכון' ואז לשאול שוב."
        )

    goal = service.pick_goal(goals, goal_name=goal_name, target_amount=amount)
    if goal is None:
        # לא זוהה יעד ברור — לא מנחשים. מציגים את היעדים לשאול שוב במדויק.
        names = "\n".join(
            f"• {g.name}"
            + (f" — יעד {engine.money(g.target_amount)}" if g.target_amount else "")
            for g in goals
        )
        return (
            "כדי לחשב מתי תגיע ליעד, אני צריך לדעת לאיזה יעד התכוונת.\n\n"
            f"**היעדים שלך:**\n{names}\n\n"
            "אפשר לשאול למשל: \"מתי אגיע לחיסכון של 200 אלף לדירה?\""
        )

    # היעד שנשאל בשאלה גובר על הסכום המוגדר בכרטיס — זה מה שהמשתמש ביקש.
    target = amount or goal.target_amount
    balance = goal.current_balance or 0

    if not target:
        return (
            f"ליעד **{goal.name}** אין סכום מוגדר, ולא נקב בעל סכום בשאלה.\n\n"
            f"נצבר עד כה: {engine.money(balance)}.\n\n"
            "אפשר לשאול למשל: \"מתי אגיע ל-200 אלף?\" ואחשב."
        )

    if balance >= target:
        return (
            f"**הגעת ליעד! 🎉**\n\n"
            f"ביעד **{goal.name}** נצבר {engine.money(balance)} — "
            f"מעל היעד של {engine.money(target)}."
        )

    remaining = target - balance

    def months_label(count: int) -> str:
        """חודש / חודשיים / N חודשים — עברית תקינה."""
        if count == 1:
            return "חודש"
        if count == 2:
            return "חודשיים"
        return f"{count} חודשים"

    lines = [
        f"**מתי אגיע ליעד — {goal.name}**",
        "",
        f"נצבר עד כה: {engine.money(balance)} מתוך {engine.money(target)}",
        f"עוד חסר: {engine.money(remaining)}",
    ]

    actual_rate, months_active = service.actual_monthly_rate(goal)
    potential_rate = service.potential_monthly_rate(user_id, year, month)

    # --- קצב בפועל: מבוסס מה שהמשתמש באמת הפקיד ---
    forecast_lines: list[str] = []
    if actual_rate > 0:
        months = service.months_to_target(balance, target, actual_rate)
        if months is not None:
            end_year, end_month = service.add_months(year, month, months)
            forecast_lines.append(
                f"• **לפי הקצב שלך בפועל** ({engine.money(actual_rate)} בחודש, "
                f"ממוצע על פני {months_active} חודשי הפקדה): "
                f"נגיע בעוד כ-{months_label(months)} — בערך ב{engine.month_label(end_year, end_month)}."
            )
    else:
        forecast_lines.append(
            "• **לפי הקצב שלך בפועל**: לא נרשמו עדיין הפקדות ביעד הזה, "
            "ולכן אין קצב שאפשר לחשב ממנו."
        )

    # --- קצב פוטנציאלי: אילו כל הסכום הפנוי הופנה ליעד ---
    if potential_rate > 0:
        months = service.months_to_target(balance, target, potential_rate)
        if months is not None:
            end_year, end_month = service.add_months(year, month, months)
            forecast_lines.append(
                f"• **אילו הפנית את כל הסכום הפנוי** ({engine.money(potential_rate)} בחודש): "
                f"נגיע בעוד כ-{months_label(months)} — בערך ב{engine.month_label(end_year, end_month)}."
            )

    if not forecast_lines:
        return (
            "\n".join(lines)
            + "\n\nאין לי קצב הפקדה ממה לחשב תחזית. "
            "אפשר להתחיל להפקיד ליעד, ואז אחשב מתי תגיע."
        )

    # המסר: הפער בין הפועל לפוטנציאלי, ומה הוא אומר למעשה.
    tail = ""
    if actual_rate > 0 and potential_rate > 0:
        if potential_rate > actual_rate * 1.1:
            tail = (
                f"\n\n**הפער שביניהם:** הסכום הפנוי שלך גבוה מההפקדה בפועל. "
                f"אם תפנה את מלוא הסכום הפנוי ליעד הזה, תגיע ליעד מהר יותר."
            )
        else:
            tail = (
                "\n\n**הפער שביניהם:** אתה כבר מפקיד בסדר גודל של הסכום הפנוי — "
                "הקצב שלך תואם את מה שהתקציב מאפשר. כל הכבוד."
            )

    return "\n".join(lines) + "\n\n**שתי התחזיות:**\n" + "\n".join(forecast_lines) + tail



def _standard_budget(session, user) -> str:
    service = BudgetService(BudgetRepository(session))
    family_size = user.family_size or 1
    result = service.get_standard_budget(family_size)

    standards = result.get("standards", [])
    if not standards:
        return "לא נמצאה טבלת תקציב סטנדרטי להשוואה."

    lines = "\n".join(
        f"• {s.get('category_name', 'ללא שם')}: {engine.money(s.get('recommended_budget', 0))}"
        for s in standards[:10]
    )

    return (
        f"**התקציב הסטנדרטי המומלץ — משפחה בת {family_size} נפשות**\n\n"
        f"{lines}\n\n"
        "אלו סכומי ייחוס להשוואה בלבד — לא חובה. הם מראים אם ההוצאה שלך "
        "בקטגוריה גבוהה, נמוכה או בטווח סביר."
    )


def _cut_ranking(session, user_id: int, year: int, month: int) -> str:
    budget_service = BudgetService(BudgetRepository(session))
    monthly_service = MonthlyExpensesSummaryService(MonthlyExpensesSummaryRepository(session))

    ranking_service = CutRankingService(
        budget_service=budget_service,
        preference_repo=UserCategoryPreferenceRepository(session),
        standard_repo=CategoryStandardRepository(session),
        analysis_service=monthly_service,
    )
    result = ranking_service.rank_categories(user_id, year, month)
    ranking = result.get("ranking", [])

    # מציגים רק קטגוריות שיש מהן מה לקצץ
    cuttable = [r for r in ranking if r.get("recommended_cut_pct", 0) > 0]
    if not cuttable:
        return (
            f"בחודש {engine.month_label(year, month)} אין קטגוריות מומלצות לקיצוץ — "
            "ההוצאות מאוזנות מול התכנון."
        )

    lines = "\n".join(
        f"• {r['category_name']}: קיצוץ מומלץ {r['recommended_cut_pct']}%"
        f" (כ-{engine.money(r.get('current_amount', 0) * r['recommended_cut_pct'] / 100)})"
        + (f" — {r['reason']}" if r.get("reason") else "")
        for r in cuttable[:6]
    )

    return (
        f"**מאיפה כדאי לקצץ — {engine.month_label(year, month)}**\n\n"
        f"{lines}\n\n"
        "הדירוג מביא בחשבון חיוניות, חשיבות אישית, מגמת ההוצאה ותקרת הקיצוץ."
    )


# ==========================================================
# עזר
# ==========================================================

def _category_list(session, user_id: int) -> list[str]:
    """שמות כל הקטגוריות — לזיהוי הקטגוריה שהמשתמש שאל עליה.

    שולף את כל הקטגוריות (לא רק כאלה שיש בהן הוצאות בחודש הנוכחי),
    כדי שגם שאלה על קטגוריה ריקה תזוהה נכון ותקבל תשובה ממוקדת.
    """
    rows = session.query(Category.category_name).all()
    return [row[0] for row in rows if row[0]]


def _goal_name_list(session, user_id: int) -> list[str]:
    """שמות יעדי החיסכון של המשתמש — לזיהוי היעד שהמשתמש שאל עליו.

    שולפים רק את השמות (בלי לתקן או לשנות דבר), כדי שה-classifier
    יוכל להתאים "לדירה" ל"ריהוט לדירה" בלי לנחש.
    """
    rows = (
        session.query(SavingsGoal.name)
        .filter(SavingsGoal.user_id == user_id)
        .all()
    )
    return [row[0] for row in rows if row[0]]
