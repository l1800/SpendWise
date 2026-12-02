"""בדיקות יחידה של מדדי הבריאות הפיננסית — ללא מסד נתונים וללא רשת.

הבדיקות מריצות את השירותים עם "מאגר" דמה קטן (dict), ולכן רצות מהר
ובכל סביבה. מיועדות גם להרצה ב-CI (ראו .github/workflows/tests.yml).
"""
import unittest

from controller.system.AdminAnalytics import _health_score, _band
from services.Finance.CategoryBehaviorService import CategoryBehaviorService
from services.Finance.FinancialStressService import FinancialStressService
from services.Finance.FinancialHealthService import FinancialHealthService
from repositories.Finance.FinancialRepository import FinancialRepository


class _FakeRepo:
    """מאגר דמה: מחזיר שורות הוצאות שנקבעו מראש."""

    def __init__(self, rows=None, pressure=0.0):
        self._rows = rows or []
        self._pressure = pressure

    def get_category_spike_data(self, user_id, year, month):
        return self._rows

    def get_financial_pressure(self, user_id, year, month):
        return self._pressure


class _NoBehavior:
    def __init__(self, score=0):
        self._score = score

    def calculate_behavior_stress(self, user_id, year, month):
        return {"behavior_stress": self._score}


def _row(current, previous, essential=False, fixed=False):
    return {
        "category_id": 1,
        "current_month_amount": current,
        "previous_month_amount": previous,
        "is_essential": essential,
        "is_fixed_cost": fixed,
    }


class AdminHealthScoreTest(unittest.TestCase):
    """_health_score: 100 = מצוין, 0 = קריטי."""

    def test_fifty_percent_ratio_is_full_score(self):
        self.assertEqual(_health_score(10_000, 5_000), 100.0)

    def test_seventy_five_percent_ratio_is_good_not_excellent(self):
        score = _health_score(10_000, 7_500)
        self.assertLess(score, 100.0)
        self.assertGreaterEqual(score, 75.0)
        self.assertEqual(_band(score), "good")

    def test_overspending_by_twenty_percent_is_watch(self):
        score = _health_score(10_000, 12_000)
        self.assertLess(score, 55.0)
        self.assertEqual(_band(score), "risk")

    def test_no_income_with_expenses_is_worst(self):
        self.assertEqual(_health_score(0, 500), 0.0)

    def test_no_income_no_expense_is_neutral_best(self):
        self.assertEqual(_health_score(0, 0), 100.0)


class SpikeStressTest(unittest.TestCase):
    def test_no_rows_is_zero(self):
        svc = FinancialStressService(_FakeRepo([]), None)
        self.assertEqual(svc.calculate_spike_stress(1, 2026, 11), {"spike_stress": 0})

    def test_stable_spending_is_low(self):
        svc = FinancialStressService(_FakeRepo([_row(1_000, 1_000)]), None)
        self.assertLessEqual(svc.calculate_spike_stress(1, 2026, 11)["spike_stress"], 10)

    def test_jump_is_high(self):
        svc = FinancialStressService(_FakeRepo([_row(5_000, 1_000)]), None)
        self.assertGreaterEqual(svc.calculate_spike_stress(1, 2026, 11)["spike_stress"], 90)

    def test_fixed_cost_jump_is_ignored(self):
        svc = FinancialStressService(
            _FakeRepo([_row(5_000, 1_000, fixed=False), _row(9_000, 3_000, fixed=True)]),
            None,
        )
        # הקפיצה בקטגוריה הקבועה לא "מדללת" את הקפיצה בגמישה
        self.assertGreaterEqual(svc.calculate_spike_stress(1, 2026, 11)["spike_stress"], 90)

    def test_only_fixed_categories_is_zero(self):
        svc = FinancialStressService(_FakeRepo([_row(9_000, 3_000, fixed=True)]), None)
        self.assertEqual(svc.calculate_spike_stress(1, 2026, 11), {"spike_stress": 0})

    def test_essential_penalty_is_milder(self):
        svc = FinancialStressService(_FakeRepo([]), None)
        flex = svc.calculate_category_stress(1_000, 500, essential=False)
        ess = svc.calculate_category_stress(1_000, 500, essential=True)
        self.assertLess(ess, flex)


class BehaviorFormulaTest(unittest.TestCase):
    def setUp(self):
        self.svc = CategoryBehaviorService()

    def test_score_is_bounded(self):
        for monthly, long_term in ((0, 0), (200, 200), (-200, -200), (50, -50)):
            score = self.svc.calculate_category_behavior(monthly, long_term, False)
            self.assertGreaterEqual(score, 0)
            self.assertLessEqual(score, 100)

    def test_improving_trend_scores_lower_than_worsening(self):
        better = self.svc.calculate_category_behavior(5, -50, False)
        worse = self.svc.calculate_category_behavior(5, 50, False)
        self.assertLess(better, worse)

    def test_essential_is_milder_than_flexible(self):
        ess = self.svc.calculate_category_behavior(40, 30, True)
        flex = self.svc.calculate_category_behavior(40, 30, False)
        self.assertLess(ess, flex)


class HealthScoreTest(unittest.TestCase):
    def _service(self, spike, behavior, budget):
        return FinancialHealthService(
            _StaticSpike(spike),
            _NoBehavior(behavior),
            _FakeRepo([], pressure=budget),
        )

    def test_weights_are_20_50_30(self):
        svc = FinancialHealthService(
            _StaticSpike(80), _NoBehavior(40), _FakeRepo([], pressure=100)
        )
        # 80*0.2 + 40*0.5 + 100*0.3 = 66
        self.assertEqual(svc.calculate_financial_score(1, 2026, 11)["ציון"], 66)

    def test_score_is_rounded_integer(self):
        svc = FinancialHealthService(
            _StaticSpike(33), _NoBehavior(33), _FakeRepo([], pressure=33)
        )
        score = svc.calculate_financial_score(1, 2026, 11)["ציון"]
        self.assertIsInstance(score, int)

    def test_bands(self):
        expectations = {10: "סיכון נמוך", 45: "סיכון בינוני", 70: "סיכון גבוה", 95: "סיכון קריטי"}
        for value, label in expectations.items():
            svc = FinancialHealthService(
                _StaticSpike(value), _NoBehavior(value), _FakeRepo([], pressure=value)
            )
            self.assertEqual(svc.calculate_financial_score(1, 2026, 11)["status"], label)

    def test_explanation_is_non_empty(self):
        svc = self._service(0, 0, 0)
        text = svc.calculate_financial_score(1, 2026, 11)["explanation"]
        self.assertTrue(text)

    def test_calm_explanation_is_single_sentence(self):
        svc = self._service(10, 10, 10)
        text = svc.calculate_financial_score(1, 2026, 11)["explanation"]
        self.assertEqual(text, "המצב הפיננסי יציב יחסית.")

    def test_explanation_lists_each_risk_factor(self):
        svc = self._service(90, 90, 90)
        text = svc.calculate_financial_score(1, 2026, 11)["explanation"]
        self.assertIn("קפיצות", text)
        self.assertIn("מגמת עלייה", text)
        self.assertIn("עומס פיננסי", text)

    def test_explanation_has_no_warning_emoji(self):
        svc = self._service(90, 90, 0)
        text = svc.calculate_financial_score(1, 2026, 11)["explanation"]
        self.assertNotIn("⚠", text)


class _PressureRepo(FinancialRepository):
    """FinancialRepository בלי מסד נתונים: הסכומים נקבעים מראש."""

    def __init__(self, income, expenses, fixed, special=0):
        self._values = (income, expenses, fixed)
        self._special = special

    def get_total_income(self, user_id, year, month):
        return self._values[0]

    def get_total_expenses(self, user_id, year, month):
        return self._values[1]

    def get_fixed_costs(self, user_id, year, month):
        return self._values[2]

    def get_special_expenses(self, user_id, year, month):
        return self._special


class FinancialPressureTest(unittest.TestCase):
    """לחץ 0 = קל, 100 = קריטי; היחס הוא הוצאות לחודש מול הכנסה."""

    def _pressure(self, income, expenses, fixed=0, special=0):
        return _PressureRepo(income, expenses, fixed, special).get_financial_pressure(1, 2026, 11)

    def test_half_income_spent_is_low(self):
        self.assertEqual(self._pressure(10_000, 5_000), 10)

    def test_exactly_income_spent_is_high_but_not_critical(self):
        self.assertEqual(self._pressure(10_000, 10_000), 80)

    def test_overspending_above_income_is_critical(self):
        self.assertEqual(self._pressure(10_000, 12_000), 100)

    def test_high_spending_with_large_fixed_costs_is_not_critical(self):
        # 9,000 קבועות ו-1,000 גמישות מתוך 10,000: היתרה הגמישה היא 1,000,
        # אבל ההוצאה הכוללת שווה להכנסה — לא קריטי.
        self.assertEqual(self._pressure(10_000, 10_000, fixed=9_000), 80)

    def test_no_income_is_critical(self):
        self.assertEqual(self._pressure(0, 500), 100)

    def test_fixed_costs_above_income_is_critical(self):
        self.assertEqual(self._pressure(5_000, 5_000, fixed=6_000), 100)

    def test_one_time_expense_lowers_pressure(self):
        # אותה הוצאה בדיוק, אך מחציתה חד-פעמית (חתונה, תיקון דוד):
        # 50% מההכנסה × 30 = 15 נקודות פחות.
        self.assertEqual(self._pressure(10_000, 11_000, special=5_000), 65)

    def test_huge_one_time_expense_does_not_erase_real_overload(self):
        # גם כשהוצאה חד-פעמית גדולה מההכנסה — ההנחה מוגבלת לחצי הכנסה:
        # 100 - 15 = 85, ולא יורדת עד אפס.
        self.assertEqual(self._pressure(10_000, 20_000, special=20_000), 85)

    def test_no_one_time_expense_is_unchanged(self):
        self.assertEqual(self._pressure(10_000, 11_000), self._pressure(10_000, 11_000, special=0))


class _StaticSpike:
    def __init__(self, value):
        self._value = value

    def calculate_spike_stress(self, user_id, year, month):
        return {"spike_stress": self._value}


if __name__ == "__main__":
    unittest.main()
