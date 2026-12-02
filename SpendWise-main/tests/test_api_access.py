"""בדיקות גישה לנתיבי ה-API — מי מורשה ומי לא.

הבדיקות מול אפליקציית Flask הבהירה (test client, בלי הפורט האמיתי)
ומשתמשות בסשן התחברות אמיתי מול המסד. אם אין חיבור למסד, הדילוג
מדווח בבירור ("skipped") ולא נחשב לכישלון.
"""
import unittest

try:
    import main
    from db_connection import SessionLocal
    from models.core.Users import User

    _session = SessionLocal()
    try:
        _DEMO_USER = _session.query(User).filter(User.role != "admin").first()
        _DEMO_EMAIL = _DEMO_USER.email if _DEMO_USER else None
        _DEMO_ID = _DEMO_USER.user_id if _DEMO_USER else None
    finally:
        _session.close()
    _DB_ERROR = None
except Exception as error:  # noqa: BLE001 — כמו db_connection חסר או מסד כבוי
    main = None
    _DEMO_EMAIL = None
    _DEMO_USER = None
    _DB_ERROR = error


class AuthRequiredTest(unittest.TestCase):
    """בלי התחברות — אין גישה לנתוני משק הבית."""

    def setUp(self):
        self.client = main.app.test_client()

    def test_me_requires_login(self):
        self.assertEqual(self.client.get("/auth/me").status_code, 401)

    def test_budget_plan_requires_login(self):
        self.assertEqual(self.client.get("/budget/plan/1/2026/11").status_code, 401)

    def test_admin_console_requires_login(self):
        self.assertEqual(self.client.get("/admin/analytics/overview").status_code, 401)

    def test_assistant_requires_login(self):
        response = self.client.post("/assistant/ask", json={"message": "שלום"})
        self.assertEqual(response.status_code, 401)

    def test_bad_password_is_rejected(self):
        response = self.client.post(
            "/auth/login", json={"email": "sara@example.com", "password": "לא-הסיסמה"}
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get("/auth/me").status_code, 401)

    def test_short_password_registration_is_rejected(self):
        response = self.client.post(
            "/auth/register",
            json={
                "first_name": "שרה",
                "last_name": "כהן",
                "email": "new@example.com",
                "password": "קצר",
                "family_size": 4,
            },
        )
        self.assertEqual(response.status_code, 400)

    def test_logout_clears_session(self):
        self.client.post("/auth/logout")
        self.assertEqual(self.client.get("/auth/me").status_code, 401)


@unittest.skipIf(main is None, f"אין חיבור למסד הנתונים: {_DB_ERROR}")
class HouseholdSessionTest(unittest.TestCase):
    """עם משתמש דמו מחובר — יש גישה רק לנתוניו שלו."""

    @classmethod
    def setUpClass(cls):
        if not _DEMO_EMAIL:
            raise unittest.SkipTest("אין משתמש דמו במסד")
        probe = main.app.test_client()
        # הסיסמה של משתמשי הדמו במסד הפיתוח
        if probe.post("/auth/login", json={"email": _DEMO_EMAIL, "password": "spendwise1234"}).status_code != 200:
            raise unittest.SkipTest("אין סיסמת דמו ידועה למשתמש הראשון")

    def setUp(self):
        self.client = main.app.test_client()
        response = self.client.post(
            "/auth/login", json={"email": _DEMO_EMAIL, "password": "spendwise1234"}
        )
        self.assertEqual(response.status_code, 200)

    def test_me_returns_own_user(self):
        body = self.client.get("/auth/me").get_json()
        self.assertEqual(body["user_id"], _DEMO_ID)

    def test_cannot_read_another_household(self):
        self.assertEqual(self.client.get("/budget/plan/2/2026/11").status_code, 403)

    def test_budget_plan_returns_numbers(self):
        response = self.client.get(f"/budget/plan/{_DEMO_ID}/2026/11")
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertIn("net_budget", body)

    def test_assistant_answers_a_question(self):
        response = self.client.post(
            "/assistant/ask", json={"message": "מה המצב שלי?"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(response.get_json()["kind"], {"data", "explain", "clarify"})

    def test_assistant_rejects_empty_message(self):
        response = self.client.post("/assistant/ask", json={"message": ""})
        self.assertEqual(response.status_code, 400)

    def test_household_cannot_open_admin_console(self):
        self.assertEqual(self.client.get("/admin/analytics/overview").status_code, 403)

    def test_cannot_read_another_households_raw_plans(self):
        # /budget/plans היה חסר ברשימת ההרשאות, ולכן היה מוגן "במקרה"
        self.assertEqual(
            self.client.get("/budget/plans?user_id=2&year=2026&month=11").status_code, 403
        )

    def test_raw_plans_of_own_household_are_allowed(self):
        response = self.client.get(
            f"/budget/plans?user_id={_DEMO_ID}&year=2026&month=11"
        )
        self.assertEqual(response.status_code, 200)

    def test_early_warning_alerts_of_another_household_are_forbidden(self):
        self.assertEqual(
            self.client.get("/api/early-warning/alerts?user_id=2&year=2026&month=11").status_code,
            403,
        )

    def test_non_numeric_user_id_is_a_bad_request(self):
        # ?user_id=abc לא אמור להפיל את השרת (500) אלא להיחשב בקשה פגומה
        self.assertEqual(
            self.client.get("/budget/status?user_id=abc&year=2026&month=11").status_code, 400
        )

    def test_missing_user_id_is_a_bad_request(self):
        self.assertEqual(
            self.client.get("/budget/status?year=2026&month=11").status_code, 400
        )

    def test_status_frame_covers_rigid_spending(self):
        # אחרי בקשת התכנית, מסגרת הביצוע אינה קטנה מן ההוצאות הקשיחות,
        # וסטטוס תכנון של ההוצאה מודד מולה ולא מול יעד הקיצוץ.
        self.client.get(f"/budget/plan/{_DEMO_ID}/2026/11")
        body = self.client.get(
            f"/budget/status?user_id={_DEMO_ID}&year=2026&month=11"
        ).get_json()
        self.assertGreaterEqual(body["plan_frame"] + 0.5, body["rigid_total"])
        self.assertGreater(body["plan_frame"], 0)
        self.assertIn(body["plan_status"], {"OK", "OVER_PLAN", "DEFICIT"})

    def test_removed_dev_endpoint_is_not_public(self):
        # /test-budget נמחק. נתיב שאינו קיים נותר 401 (לא 200) גם
        # למשתמש מחובר — אין דרך ליטול אתו מידע.
        self.assertNotEqual(self.client.get("/test-budget").status_code, 200)


if __name__ == "__main__":
    unittest.main()
