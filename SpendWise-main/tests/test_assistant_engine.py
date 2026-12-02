"""בדיקות מנוע העוזר החכם — זיהוי כוונה, טווח זמן ומילוט.

המנוע מבוסס חוקים בלבד (ללא מודל שפה), ולכן הבדיקות דטרמיניסטיות:
אותה שאלה על אותה רשימת קטגוריות — אותה תשובה, בכל מקום ובכל פעם.

שימו לב: לכל בדיקה רשימת קטגוריות מפורשת, כי זיהוי הקטגוריה תלוי
בקטגוריות שקיימות אצל אותו משתמש. בלי רשימה, "על מזון" אינו מזוהה.
"""
import unittest
from datetime import date

from services.system import AssistantEngine as engine

CATEGORIES = ["מזון", "שכר דירה", "חינוך", "צדקה ומעשרות", "ביגוד"]
GOALS = ["דירה", "ריהוט לדירה"]


class TimeScopeTest(unittest.TestCase):
    def test_default_is_current_month(self):
        self.assertEqual(engine.detect_time_scope("כמה הוצאנו?"), "current")

    def test_previous_month(self):
        self.assertEqual(engine.detect_time_scope("כמה הוצאנו בחודש שעבר?"), "previous")

    def test_three_months(self):
        self.assertEqual(engine.detect_time_scope("מה המצב ברבעון האחרון?"), "last_3")

    def test_last_year(self):
        self.assertEqual(engine.detect_time_scope("כמה הוצאנו בשנה האחרונה?"), "last_year")

    def test_previous_month_crosses_year_boundary(self):
        self.assertEqual(engine.resolve_period("previous", date(2026, 1, 15)), (2025, 12))

    def test_three_months_crosses_year_boundary(self):
        self.assertEqual(engine.resolve_period("last_3", date(2026, 2, 15)), (2025, 12))

    def test_current_month(self):
        self.assertEqual(engine.resolve_period("current", date(2026, 11, 2)), (2026, 11))

    def test_previous_month_range_ends_before_this_month(self):
        start, end = engine.period_range("previous", date(2026, 1, 15))

        self.assertEqual((start.year, start.month, start.day), (2025, 12, 1))
        self.assertEqual((end.year, end.month, end.day), (2025, 12, 31))

    def test_last_year_is_twelve_months_back(self):
        months = engine.period_months("last_year", date(2026, 3, 10))

        self.assertEqual(len(months), 12)
        self.assertEqual(months[0], (2025, 4))
        self.assertEqual(months[-1], (2026, 3))

    def test_last_year_resolves_to_the_current_month_as_its_last_month(self):
        # "בשנה האחרונה" מסתיימת בחודש הנוכחי — לא בשנה קלנדרית קודמת
        self.assertEqual(engine.resolve_period("last_year", date(2026, 5, 1)), (2026, 5))

    def test_last_year_crosses_year_boundary(self):
        months = engine.period_months("last_year", date(2026, 1, 20))

        self.assertEqual(months[0], (2025, 2))
        self.assertEqual(months[-1], (2026, 1))

    def test_three_months_starts_three_months_before_now(self):
        start, end = engine.period_range("last_3", date(2026, 2, 15))

        self.assertEqual((start.year, start.month, start.day), (2025, 12, 1))
        # הטווח נגמר היום — לא בסוף חודש עתידי שאין בו נתונים.
        self.assertEqual((end.year, end.month, end.day), (2026, 2, 15))


class FormattingTest(unittest.TestCase):
    def test_money_rounds_and_separates_thousands(self):
        self.assertEqual(engine.money(12345.6), '12,346 ש"ח')

    def test_money_of_zero_is_not_empty(self):
        self.assertEqual(engine.money(0), '0 ש"ח')

    def test_money_of_none_is_zero(self):
        self.assertEqual(engine.money(None), '0 ש"ח')

    def test_money_rounds_half_up_not_to_even(self):
        # round() של פייתון מעגל 0.5 לזוגי; בשקלים מצפים לגלגול כלפי מעלה.
        self.assertEqual(engine.money(2.5), '3 ש"ח')
        self.assertEqual(engine.money(0.5), '1 ש"ח')

    def test_month_label(self):
        self.assertEqual(engine.month_label(2026, 11), "נובמבר 2026")

    def test_normalize_ignores_nikud_and_punctuation(self):
        self.assertEqual(engine.normalize("מָה הַמַּצָּב?"), engine.normalize("מה המצב"))


class ClassifyTest(unittest.TestCase):
    def _classify(self, text):
        return engine.classify(text, CATEGORIES, GOALS)

    def _kind(self, text):
        return self._classify(text)["kind"]

    def test_savings_forecast_question_is_understood(self):
        decision = engine.classify(
            'מתי אגיע לחיסכון של 20000 ש"ח לדירה?', CATEGORIES, GOALS
        )

        self.assertEqual(decision["kind"], "data")
        self.assertEqual(decision["intent_id"], "data_savings_forecast")
        self.assertEqual(decision["amount"], 20000)

    def test_spending_question_is_data(self):
        decision = self._classify("כמה הוצאנו על מזון החודש?")

        self.assertEqual(decision["kind"], "data")
        self.assertEqual(decision["intent_id"], "data_expenses_by_category")
        self.assertEqual(decision["category_hint"], "מזון")

    def test_spending_question_with_definite_article(self):
        # "על המזון" — ה' הידיעה אינה מפריעה למנוע
        decision = self._classify("כמה הוצאנו על המזון?")

        self.assertEqual(decision["kind"], "data")
        self.assertEqual(decision["category_hint"], "מזון")

    def test_where_does_the_money_go_is_expenses_data(self):
        decision = self._classify("לאן הולך הכסף?")

        self.assertEqual(decision["kind"], "data")
        self.assertEqual(decision["intent_id"], "data_expenses_by_category")
        self.assertIsNone(decision["category_hint"])

    def test_concept_question_is_explanation(self):
        decision = self._classify("מה זה תקציב נטו?")

        self.assertEqual(decision["kind"], "explain")
        self.assertEqual(decision["topic_id"], "net_budget")

    def test_income_question_is_not_expenses(self):
        decision = self._classify("כמה הכנסות היו לי החודש?")

        self.assertEqual(decision["kind"], "data")
        self.assertEqual(decision["intent_id"], "data_income_total")

    def test_empty_message_is_clarification(self):
        self.assertEqual(self._kind(""), "clarify")

    def test_unclear_message_is_clarification(self):
        self.assertEqual(self._kind("שלום"), "clarify")


class CategoryHintTest(unittest.TestCase):
    def test_finds_category_with_definite_article(self):
        self.assertEqual(engine.extract_category_hint("כמה הוצאנו על המזון?", CATEGORIES), "מזון")

    def test_finds_category_with_prefix_letter(self):
        self.assertEqual(engine.extract_category_hint("מה עם ביגוד החודש?", CATEGORIES), "ביגוד")

    def test_returns_none_for_unknown_category(self):
        self.assertIsNone(engine.extract_category_hint("כמה הוצאנו על טיסות?", CATEGORIES))

    def test_finds_long_category_name_from_short_name(self):
        # "צדקה" הוא שם חלקי של "צדקה ומעשרות" — והמילון מכיר את השם המלא
        self.assertEqual(
            engine.extract_category_hint("כמה נתנו לצדקה?", CATEGORIES), "צדקה ומעשרות"
        )

    def test_finds_synonym_of_the_user_category(self):
        # הקטגוריה אצל המשתמש נקראת בשם הרשמי של המילון, והמילה "אוכל" שייכת אליה
        categories = ["מזון וסופרמרקט", "שכירות / משכנתא"]
        self.assertEqual(
            engine.extract_category_hint("כמה הוצאנו על אוכל?", categories),
            "מזון וסופרמרקט",
        )
        self.assertEqual(
            engine.extract_category_hint("כמה עלה לנו שכר דירה?", categories),
            "שכירות / משכנתא",
        )

    def test_does_not_invent_category_that_does_not_exist(self):
        self.assertIsNone(engine.extract_category_hint("מה עם אוכל בחוץ?", CATEGORIES))


if __name__ == "__main__":
    unittest.main()
