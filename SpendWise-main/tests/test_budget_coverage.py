"""בדיקות לוגיקת כיסוי התקציב — ללא מסד נתונים וללא רשת.

שתי התכונות הנבדקות:
1. חיוני-גמיש נקצץ רק מן הפער שבין ההוצאה לתקרה לפי נפשות, ולא
   מן התשלום החייב עצמו.
2. מסגרת התכנית (plan_frame) אינה יורדת מן ההוצאות הקשיחות.
"""
import unittest

from services.Finance.CutRankingService import CutRankingService
from services.Finance.CutAllocationService import CutAllocationService
from services.Finance.BudgetBuilderService import BudgetBuilderService


# ── כפילים לבדיקה ──


class _Std:
    def __init__(self, category_id, is_essential, is_fixed_cost,
                 amount_per_person=0, max_cut_percent=100):
        self.category_id = category_id
        self.is_essential = is_essential
        self.is_fixed_cost = is_fixed_cost
        self.amount_per_person = amount_per_person
        self.max_cut_percent = max_cut_percent


class _StandardRepo:
    session = None  # _family_size → 1

    def __init__(self, standards):
        self._standards = standards

    def get_all(self):
        return list(self._standards.values())


class _Svc:
    def __init__(self, value):
        self._value = value

    def __getattr__(self, name):
        return lambda *a, **k: self._value


class _BudgetService:
    def __init__(self, categories):
        self._categories = categories

    def get_monthly_expenses_by_category(self, user_id, year, month):
        return {"categories": self._categories}


def _category(cid, name, amount, essential):
    return {
        "category_id": cid,
        "category_name": name,
        "total_amount": amount,
        "is_essential": essential,
    }


def _ranking(standards, categories):
    service = CutRankingService(
        budget_service=_BudgetService(categories),
        preference_repo=_Svc([]),
        standard_repo=_StandardRepo(standards),
        analysis_service=_Svc({"categories": []}),
    )
    return service.rank_categories(1, 2026, 11)


def _row(ranking, cid):
    return next(r for r in ranking["ranking"] if r["category_id"] == cid)


# ── תקרת החיוני ──


class EssentialCeilingTest(unittest.TestCase):

    def test_essential_above_ceiling_is_cut_only_on_the_excess(self):
        """נפש אחת × 700 = תקרה 700 לתקרה; הוצאה 3,200 → קיצוץ ≤ 2,500."""
        ranking = _ranking(
            {10: _Std(10, True, False, amount_per_person=700)},
            [_category(10, "מזון", 3200, True)],
        )
        row = _row(ranking, 10)
        self.assertGreater(row["recommended_cut_pct"], 0)
        self.assertAlmostEqual(row["standard_ceiling_ratio"], 0.7812, places=4)
        allocation = CutAllocationService(None, None, None).allocate_cuts(
            ranking["ranking"], total_cut=10_000
        )
        cut = next(a for a in allocation["allocation"] if a["category_id"] == 10)
        self.assertLessEqual(cut["cut_amount"], 2500 + 0.01)

    def test_essential_close_to_ceiling_gets_no_cut(self):
        ranking = _ranking(
            {10: _Std(10, True, False, amount_per_person=700)},
            [_category(10, "מזון", 700, True)],
        )
        row = _row(ranking, 10)
        self.assertEqual(row["recommended_cut_pct"], 0)
        self.assertEqual(row["standard_ceiling_ratio"], 0.0)

    def test_essential_without_standard_keeps_old_behavior(self):
        """בלי סטנדרט אין תקרה — מתנהגים כמו קודם (קיצוץ מינורי מותר)."""
        ranking = _ranking(
            {},
            [_category(11, "חיוני בלי סטנדרט", 1000, True)],
        )
        row = _row(ranking, 11)
        self.assertIsNone(row["standard_ceiling_ratio"])
        self.assertIn(row["recommended_cut_pct"], (0, 3, 5))

    def test_fixed_cost_is_never_cut(self):
        ranking = _ranking(
            {1: _Std(1, True, True, amount_per_person=1000)},
            [_category(1, "שכירות", 6000, True)],
        )
        row = _row(ranking, 1)
        self.assertEqual(row["recommended_cut_pct"], 0)
        self.assertEqual(row["max_pct"], 0)
        self.assertIsNone(row["standard_ceiling_ratio"])


# ── מסגרת התכנית ──


def _rank_row(cid, name, amount, essential, fixed=False, pct=0):
    return {
        "category_id": cid,
        "category_name": name,
        "current_amount": amount,
        "is_essential": essential,
        "is_fixed_cost": fixed,
        "recommended_cut_pct": pct,
        "max_pct": 0 if fixed else 100,
        "importance_score": 50,
    }


def _build(rank, net_income, total_cut=0):
    allocation = CutAllocationService(None, None, None).allocate_cuts(
        rank, total_cut=total_cut
    )["allocation"]
    return BudgetBuilderService().build_next_month_budget(
        ranking=rank, allocation=allocation,
        net_budget={"net_budget": net_income},
        total_cut_needed=total_cut,
    )


class BuilderFrameTest(unittest.TestCase):

    def test_frame_never_below_rigid_spending(self):
        """הכנסה 10,000; קבועות 7,000; חיוני 5,000 → מסגרת ≥ 12,000."""
        rank = [
            _rank_row(1, "שכירות", 7000, True, fixed=True),
            _rank_row(2, "מזון", 5000, True),
            _rank_row(3, "בילויים", 2000, False, pct=30),
        ]
        result = _build(rank, net_income=10_000, total_cut=4_000)
        self.assertGreaterEqual(result["plan_frame"], result["rigid_total"])
        self.assertEqual(result["rigid_total"], 12_000)
        self.assertEqual(result["rigid_overrun"], 2_000)

    def test_fixed_costs_are_kept_in_full(self):
        rank = [
            _rank_row(1, "שכירות", 7000, True, fixed=True),
            _rank_row(3, "בילויים", 2000, False, pct=30),
        ]
        result = _build(rank, net_income=5_000, total_cut=4_000)
        fixed_row = next(b for b in result["budget"] if b["category_id"] == 1)
        self.assertEqual(fixed_row["planned_amount"], 7000)
        self.assertEqual(fixed_row["cut_amount"], 0)


if __name__ == "__main__":
    unittest.main()
