from flask import Blueprint, request, jsonify

from db_connection import SessionLocal

from services.Finance.CutAllocationService import CutAllocationService
from services.Finance.budget_service import BudgetService
from repositories.Finance.BudgetRepository import BudgetRepository
from repositories.core.UserSavingGoalRepository import UserSavingGoalRepository
from repositories.core.CategoryStandard import CategoryStandardRepository

cut_blueprint = Blueprint("cut", __name__, url_prefix="/cut")

# ברירת מחדל לקטגוריות שלא זוהה להן אחוז קיצוץ — 0% כדי לא לקצץ בטעות
DEFAULT_RECOMMENDED_PCT = 0
DEFAULT_MAX_PCT = 100


def _get_services(session):
    """בונה את השירותים עם כל התלויות שהבנאים שלהם דורשים."""
    budget_repo = BudgetRepository(session)
    saving_repo = UserSavingGoalRepository(session)
    standard_repo = CategoryStandardRepository(session)

    budget_service = BudgetService(budget_repo)
    cut_service = CutAllocationService(
        budget_service=budget_service,
        saving_repo=saving_repo,
        standard_repo=standard_repo
    )
    return cut_service


def _normalize_ranking(raw_ranking):
    """
    ממפה את הקלט מהבקשה לצורת ה-ranking שהשירות מצפה לה:
    category_id, category_name, current_amount, recommended_cut_pct, max_pct.
    """
    ranking = []
    for item in raw_ranking or []:
        ranking.append({
            "category_id": item.get("category_id"),
            "category_name": item.get("category_name", ""),
            "current_amount": float(item.get("current_amount", 0) or 0),
            "recommended_cut_pct": float(
                item.get("recommended_cut_pct", DEFAULT_RECOMMENDED_PCT) or 0
            ),
            "max_pct": float(item.get("max_pct", DEFAULT_MAX_PCT) or 0),
        })
    return ranking


@cut_blueprint.route('/allocate', methods=['POST'])
def allocate_cuts():
    session = SessionLocal()
    try:
        data = request.get_json(silent=True) or {}

        user_id = data.get("user_id")
        if user_id is None:
            return jsonify({"error": "user_id הוא שדה חובה"}), 400

        ranking = _normalize_ranking(data.get("ranking", []))
        if not ranking:
            return jsonify({"error": "ranking ריק — אין קטגוריות לחישוב"}), 400

        # net_budget יכול להגיע או כדיקשנרי מ-BudgetService.calculate_net_budget(),
        # או כמספר גולמי. דיקשנרי נשאר כמו שהוא, מספר נעטף בצורה שהשירות מצפה לה.
        net_budget = data.get("net_budget")
        if net_budget is None:
            return jsonify({"error": "net_budget הוא שדה חובה"}), 400
        if isinstance(net_budget, dict):
            net_budget = dict(net_budget)
            net_budget.setdefault("net_budget", 0)
            net_budget["net_budget"] = float(net_budget.get("net_budget") or 0)
        else:
            net_budget = {"net_budget": float(net_budget)}

        stress_score = float(data.get("stress_score", 0) or 0)
        family_size = int(data.get("family_size", 1) or 1)
        year = data.get("year")
        month = data.get("month")

        service = _get_services(session)

        total_cut = service.calculate_total_cut_needed(
            ranking=ranking,
            net_budget=net_budget,
            stress_score=stress_score,
            user_id=user_id,
            family_size=family_size,
            year=year,
            month=month
        )

        result = service.allocate_cuts(ranking=ranking, total_cut=total_cut)

        return jsonify({
            "total_cut_needed": total_cut,
            "result": result
        }), 200

    except Exception as e:
        session.rollback()
        return jsonify({"error": str(e)}), 400

    finally:
        session.close()
