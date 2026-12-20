from flask import Blueprint, jsonify, request
from sqlalchemy import and_, extract, func
from datetime import date
from db_connection import SessionLocal

from services.container import build_plan_service
from models.Finance.Incomes import Income
from models.Finance.IncomeFrequency import IncomeFrequency

budget_plan_controller = Blueprint("budget_plan", __name__)


# ── build plan (existing) ──

@budget_plan_controller.route("/budget/plan/<int:user_id>/<int:year>/<int:month>")
def get_budget_plan_route(user_id, year, month):
    session = SessionLocal()
    try:
        svc, _, _ = build_plan_service(session)
        result = svc.build_plan(user_id=user_id, year=year, month=month)
        return jsonify(result), 200
    except Exception:
        session.rollback()
        raise  # מטפל השגיאות המרכזי מחזיר הודעה כללית ומזהה ללוג
    finally:
        session.close()


# ── status: what the user sees mid-month ──

@budget_plan_controller.route("/budget/status", methods=["GET"])
def get_budget_status():
    """
    Returns "how much did I spend in each category out of my planned budget"
    for the current month, plus any active EarlyWarning alerts.
    """
    user_id = request.args.get("user_id", type=int)
    if user_id is None:
        return jsonify({"success": False, "message": "חסר user_id"}), 400

    # defaults to current year/month
    today = date.today()
    year = request.args.get("year", today.year, type=int)
    month = request.args.get("month", today.month, type=int)

    session = SessionLocal()
    try:
        _, plan_repo, early_warning_service = build_plan_service(session)

        # 1. load saved plan
        plan_rows = plan_repo.get_plan_for_month(user_id, year, month)

        if not plan_rows:
            return jsonify({
                "success": False,
                "message": f"No budget plan found for {year}-{month}. "
                           f"Run POST /budget/plan first."
            }), 404

        # אומדן הכנסה — לחישוב גירעון/יתרה במצב התקציב
        freq_names = {
            fid: (name or "").lower()
            for fid, name in session.query(
                IncomeFrequency.frequency_id, IncomeFrequency.frequency_name
            ).all()
        }
        # הסכימה עצמה נעשית ב-SQL: GROUP BY לפי תדירות, ועבור ההכנסה
        # של החודש הנבחר filter נפרד. כך אין טעינת שורות ובחירתן ב-Python,
        # והביטוי מופיע ב-SQL רק במקום שבו הוא מוגדר (SQL Server
        # דורש שביטוי ה-GROUP BY יהיה זהה לביטוי הנבחר).
        in_month = and_(
            Income.date.is_not(None),
            extract("year", Income.date) == year,
            extract("month", Income.date) == month,
        )
        by_frequency = func.sum(Income.amount).label("total")

        def _sum_by_frequency(*filters):
            query = session.query(Income.frequency_id, by_frequency).filter(
                Income.user_id == user_id, *filters
            )
            return dict(query.group_by(Income.frequency_id).all())

        all_totals = _sum_by_frequency()
        month_totals = _sum_by_frequency(in_month)

        def _to_monthly(amount, frequency_id):
            fname = freq_names.get(frequency_id, "")
            if "חד" in fname or "once" in fname:
                # הכנסה חד-פעמית אינה הכנסה שוטפת ואינה נספרת לתקציב החודשי
                return 0.0
            if "שנת" in fname or "year" in fname:
                return amount / 12
            if "שבוע" in fname or "week" in fname:
                return amount * 4.33
            if "יומ" in fname or "day" in fname:
                return amount * 30
            return amount

        income_total = 0.0
        month_income = 0.0
        for frequency_id in all_totals.keys() | month_totals.keys():
            income_total += _to_monthly(all_totals.get(frequency_id) or 0, frequency_id)
            month_income += _to_monthly(month_totals.get(frequency_id) or 0, frequency_id)

        plan_rows_total = round(sum(r.planned_amount for r in plan_rows), 2)
        # סך ההוצאות הקשיחות (קבועות + חיוניות) בשורות התכנית. הן תשלום
        # מחויב ולא "חריגה" — לכן המסגרת אינה יכולה לרדת מתחתיהן. בלעדי
        # החישוב הזה (שהיה מונח ב-BudgetBuilderService) המסגרת הייתה
        # סכום planned_amount בלבד, והסטטוס הציג למשל 2206% חריגה, כי
        # השווה את ההוצאה מול יעד קיצוץ קטן מן ההוצאה עצמה.
        # הדרך היחידה לדעת אותה בוודאות בלי לשנות את סכימת הטבלה היא
        # חישוב מחדש באמצעות אותו בונה שיצר את התכנית — בלי שמירה
        # ל-DB ובלי כתיבת התראות (persist=False).
        try:
            rebuilt, _, _ = build_plan_service(session)
            fresh = rebuilt.build_plan(
                user_id=user_id, year=year, month=month, persist=False
            )
            rigid_total = float(fresh.get("rigid_total") or 0)
        except Exception:  # noqa: BLE001 — הסטטוס חייב לחזור גם בלי זה
            rigid_total = 0.0
        plan_frame = round(max(plan_rows_total, rigid_total), 2)

        # rebuild the plan dict shape that check_spending_vs_budget expects
        plan_dict = {
            # monthly_limit = ההוצאה המתוכננת — יעד הביצוע של התכנית
            # (ולא ההוצאה בפועל של החודש).
            "monthly_limit": plan_rows_total,
            # מסגרת הביצוע: לא מתחת להוצאות הקשיחות.
            "plan_frame": plan_frame,
            "rigid_total": rigid_total,
            "rigid_overrun": round(max(0.0, rigid_total - month_income), 2)
            if month_income > 0 else 0.0,
            # הכנסת החודש עצמו, כמו calculate_net_budget. הרשומות הכנסה
            # נרשמות בכל חודש מחדש (יתרה מספר-1 עד מספר-18 בכל החודש),
            # ולכן סיכום כל ההיסטוריה הכפיל אותה פי כפולת החודשים
            # (112 אלף במקום 6 כפול 18 אלף).
            "income": round(month_income, 2),
            "budget": [
                {
                    "category_id": r.category_id,
                    "planned_amount": r.planned_amount,
                    # בלי דגל הקבועות, ההוצאות הקבועות נספרות כחריגה גמישה
                    # בסטטוס החודשי, והמשתמש מקבל התראת בזבוז על שכירות.
                    "is_fixed_cost": bool(
                        r.category
                        and r.category.category_standard
                        and r.category.category_standard.is_fixed_cost
                    ),
                    "category_name": r.category.category_name if r.category else "",
                }
                for r in plan_rows
            ]
        }

        # 2. run early warning check (returns spending status per category)
        warning_result = early_warning_service.check_spending_vs_budget(
            user_id, year, month, plan_dict
        )

        # גבולות התכנית עצמה: אותה תשובה כמו /budget/plan, כדי שמסך
        # ההוצאות המתוכנן וסטטוס התכנית לא ייראו שונים בכל מסך.
        # מדידה מול המסגרת האמיתית (plan_frame) ולא מול יעד הקיצוץ
        # (monthly_limit), שהוא תמיד קטן ממנה — אחרת כל חודש נראה
        # כחריגה גם כשהוצאותיו בדיוק לפי התכנית.
        plan_total = plan_dict["plan_frame"]
        spent_total = warning_result["general"]["total_spent"]
        # תכנון מול תכנון:הסטטוס על ההחלטה האם התכנית עצמה נכנסת בהכנסה,
        # ולא על ההוצאה בפועל של החודש (שהיא כבר בפירוט ב-status).
        remaining_balance = round(month_income - plan_total, 2)
        if plan_total > month_income + 0.5:
            plan_status = "DEFICIT"
        elif spent_total > plan_total + 0.5:
            plan_status = "OVER_PLAN"
        else:
            plan_status = "OK"

        return jsonify({
            "year": year,
            "month": month,
            "monthly_limit": plan_dict["monthly_limit"],
            "plan_frame": plan_dict["plan_frame"],
            "rigid_total": rigid_total,
            # גירעון קשיח = תוכנית ההכנסה מול ההוצאות הקשיחות. שלילי (0)
            # כשההוצאות הקשיחות נכנסות בהכנסה.
            "rigid_overrun": round(max(0.0, rigid_total - month_income), 2),
            "income": plan_dict["income"],
            # היתרה או הגירעון החודשי, לאור התכנית ולפי הכנסת החודש.
            # שלילי = גירעון, חיובי = יתרה. זה המספר שהמשתמש צריך לראות
            # לצד האחוז, במקום אחוז בודד שיכול להטעות.
            "remaining_balance": remaining_balance,
            "remaining_deficit": round(max(0.0, -remaining_balance), 2),
            "plan_status": plan_status,
            "status": warning_result,
        }), 200

    except Exception:
        session.rollback()
        raise  # מטפל השגיאות המרכזי מחזיר הודעה כללית ומזהה ללוג
    finally:
        session.close()


# ── view raw Budget_Plans data ──

@budget_plan_controller.route("/budget/plans", methods=["GET"])
def get_budget_plans_data():
    """
    Returns raw data from Budget_Plans table.
    Use: GET /budget/plans?user_id=1&year=2026&month=7
    """
    user_id = request.args.get("user_id", type=int)
    if user_id is None:
        return jsonify({"success": False, "message": "חסר user_id"}), 400
    today = date.today()
    year = request.args.get("year", today.year, type=int)
    month = request.args.get("month", today.month, type=int)

    session = SessionLocal()
    try:
        _, plan_repo, _ = build_plan_service(session)
        rows = plan_repo.get_plan_for_month(user_id, year, month)
        return jsonify({
            "year": year,
            "month": month,
            "count": len(rows),
            "plans": [
                {
                    "plan_id": r.plan_id,
                    "user_id": r.user_id,
                    "category_id": r.category_id,
                    "planned_amount": r.planned_amount,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in rows
            ]
        }), 200

    except Exception:
        session.rollback()
        raise  # מטפל השגיאות המרכזי מחזיר הודעה כללית ומזהה ללוג
    finally:
        session.close()
