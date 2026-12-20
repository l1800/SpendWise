# שקלול — SpendWise

מערכת חכמה לניהול כלכלת הבית: קליטת הכנסות והוצאות, ניתוח פיננסי רב־ממדי,
ודירוג ובנייה של תקציב חודשי מותאם אישית — כולל המלצות קיצוץ מפורטות לכל
קטגוריית הוצאה, התראות מוקדמות בזמן אמת ועוזר חכם מבוסס כללים.

- **צד שרת:** Python 3.13 · Flask · SQLAlchemy 2 · SQL Server
- **צד לקוח:** React 19 · TypeScript · Vite · Material UI v7 (RTL)
- **פרויקט פרקטיקום:** סמינר גור — בני ברק · מנחה: נעמה בן חמו
- **מפתחות:** לאה הנדלס · גיטי וייס

---

## הרצה מקומית

### 1. צד השרת

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
```

הגדרת חיבור למסד הנתונים ב-`db_connection.py`, דרך משתני סביבה:

| משתנה | ברירת מחדל | תיאור |
|---|---|---|
| `SPENDWISE_DATABASE_URL` | — | כתובת חיבור שלמה (גוברת על כל היתר) |
| `SPENDWISE_DB_SERVER` | `localhost` | שרת SQL Server |
| `SPENDWISE_DB_NAME` | `smart_Encomy` | שם המסד |
| `SPENDWISE_SQL_ECHO` | `0` | `1` מדפיס את כל השאילתות |
| `SPENDWISE_SESSION_SECRET` | אקראי בכל עלייה | מפתח חתימת ה-session |
| `SPENDWISE_COOKIE_SECURE` | `0` | `1` מאחורי HTTPS |

חיבור ברירת המחדל הוא `trusted_connection` (אימות Windows). בפיתוח ניתן
להעביר `SPENDWISE_DATABASE_URL=sqlite:///dev.db` ולהריץ מול מסד מקומי.

```bash
.venv/Scripts/python main.py        # http://localhost:5000
```

### 2. צד הלקוח

```bash
cd client
npm install
npm run dev                          # http://localhost:5173
```

ה-dev-proxy ב-`vite.config.ts` מפנה בקשות API ל-`http://localhost:5000`.

### כניסת מנהל/משק בית לדוגמה

| תפקיד | אימייל | סיסמה |
|---|---|---|
| משק בית | `sara@example.com` | `spendwise1234` |

---

## ארכיטקטורה — חמש שכבות

```
client/  (React + TS)
   │  HTTP/JSON
   ▼
controller/   ← Flask Blueprints + אימות והרשאות (auth_controller)
   ▼
dto/          ← אובייקטי קלט/פלט ובדיקות תקינות
   ▼
services/     ← לוגיקה עסקית (מנוע ההמלצות)
   ▼
repositories/ ← גישה לנתונים (שאילתות SQLAlchemy)
   ▼
models/       ← מיפוי ORM לטבלאות
   ▼
SQL Server (smart_Encomy)
```

כל שכבת controller פותחת `SessionLocal()`, סוגרת ב-`finally`, ומחזירה
`jsonify(...), status`. אף שכבת שירות אינה נוגעת ב-`request` או ב-`session`.

---

## מנוע ההמלצות — הפייפליין המרכזי

`services/Finance/BudgetPlanService.build_plan()` מריץ את כל השלבים ומחזיר
תוכנית אחת מלאה (`headline`, `sections`, `early_warning`, `health_score`):

| שלב | רכיב | פלט |
|---|---|---|
| 1 | `BudgetService.calculate_net_budget` | הכנסות פחות הוצאות קבועות |
| 2 | `BudgetService.get_monthly_expenses_by_category` | הוצאות בפועל לפי קטגוריה |
| 3 | `CutRankingService.rank_categories` | ציון קיצוץ ואחוז מומלץ לכל קטגוריה |
| 4 | `FinancialHealthService.calculate_financial_score` | ציון בריאות 0–100 |
| 5 | `CutAllocationService.calculate_total_cut_needed` | יעד קיצוץ כולל |
| 6 | `CutAllocationService.allocate_cuts` | חלוקה בפועל בין הקטגוריות |
| 7 | `BudgetBuilderService.build_next_month_budget` | תקציב מתוכנן + מידת כאב |
| 8 | `BudgetPlanRepository.save_plan_for_month` | שמירה בטבלת `Budget_Plans` |
| 9 | `RecommendationTextService.generate` | הסבר בעברית למשתמש |
| 10 | `EarlyWarningService.check_spending_vs_budget` | התראות בזמן אמת |

### ציון הבריאות הפיננסית

`score = spike·0.20 + behavior·0.50 + budget_pressure·0.30`

- **spike** (`FinancialStressService`) — קפיצות חריגות מול החודש הקודם
- **behavior** (`BehaviorStressService`) — מגמות לטווח ארוך, עם ריכוך `100·s/(s+60)`
- **budget_pressure** (`FinancialRepository`) — יחס הוצאות להכנסה

### דירוג לקיצוץ

`cut_score = non_essential·0.35 + low_importance·0.20 + weight·0.25 + trend·0.20`

הוצאות קבועות אינן נדחקות. הוצאות חיוניות מקבלות קיצוץ מוגבל (עד 5%),
ומרות קטגוריות לא־חיוניות לפי עוצמת הציון (10–30%). הסולם הקנוני של
חשיבות הוא 0–100.

### חלוקת הקיצוץ

יעד הקיצוץ =
`גירעון חודש קודם + לחץ עתידי (stress) + יעד חיסכון + פער מול התקן`,
חסום לגג הקיצוץ האפשרי בפועל. החלוקה מכבדת את `max_cut_percent` לכל
קטגוריה, ומפזרת את היתרה מחדש עד למיצוי או לשוויון.

### בניית התקציב

ארבעה שלבים: תקרת הוצאות קשיחות → תיקון גמישות → קיצוץ עדין (עד 20%/10%
לקטגוריה) → בורא מסגרת ביחס פרופורציונלי. כל קטגוריה מקבלת סטטוס
(`covered` / `protected` / `reduced` / `unchanged`) והסבר בעברית.

---

## עוזר חכם — מבוסס כללים, ללא LLM

`services/system/AssistantEngine.py` מזהה כוונת השאלה (סיווג לפי מילות
מפתח והקשר), שולף את הנתונים מהשירותים המתאימים ומשיב בעברית ישירה —
כולל תחזית חיסכון (`SavingsForecastService`: כמה זמן עד ליעד, בשני
מסלולים — לפי הפקדות בפועל ולפי עודף פנוי).

---

## API עיקרי

| Method | Route | תיאור |
|---|---|---|
| POST | `/auth/register` · `/auth/login` · `/auth/logout` | ניהול משתמשים |
| GET | `/auth/me` · `/auth/catalog` | פרופיל וקטלוג קטגוריות |
| GET | `/budget/plan/<user_id>/<year>/<month>` | בנייה ושמירת תוכנית |
| GET | `/budget/status?user_id=&year=&month=` | ביצוע מול תוכנית |
| POST | `/cut/allocate` | חישוב וחלוקת קיצוץ |
| GET | `/api/early-warning/alerts?user_id=&year=&month=` | התראות לחודש |
| PUT | `/api/early-warning/alerts/<id>/dismiss` | דחיית התראה |
| POST | `/assistant/ask` | שאלה לעוזר החכם |
| GET/POST | `/savings/...` | יעדי חיסכון ותנועות |

**הרשאות:** כל נתיב (למעט הרשמה/התחברות) דורש session, ונתיב שאינו רשום
במפורש ב-`auth_controller.register_auth_middleware` סגור כברירת מחדל (403).
משק בית ניגש רק לנתונים שלו — `user_id` בגוף הבקשה חייב להתאים למשתמש
המחובר, ובנתיבי הבית (הוצאות, הכנסות, חיסכון) הוא נקבע בשרת ואינו נלקח
מהבקשה.

### חוזה הבקשות

- מפתחות ה-JSON הם באנגלית, ב-`snake_case`, ומתארים את השדה: `user_id`,
  `amount`, `date`, `category_id`, `expense_type_id`, `frequency_id`,
  `target_amount`.
- מבנה במעטפת אחיד לשגיאה: `{"success": false, "error": "<הודעה>", "message": "<הודעה>"}`
  (בשגיאות פנימיות נוספים גם `reference` — מזהה קצר לחיפוש בלוג).
- גוף הבקשה נבדק בקפדנות: מפתח שאינו מוכר מוחזר כ-400, כך שאי אפשר
  להזריק שדות כמו `role` או `user_id` של משק בית אחר.
- טקסט חריגה פנימי אינו מוחזר ללקוח לעולם; הפרטים המלאים נרשמים בלוג
  (`controller/core/error_handlers.py`).

---

## בדיקות

```bash
.venv/Scripts/python -m unittest discover -s tests -t .
```

הבדיקות רצות גם מול SQL Server וגם מול SQLite (זה מה ש-CI מריץ):

```bash
SPENDWISE_DATABASE_URL="sqlite:///./ci-check.db" python -m unittest discover -s tests -t .
```

---

## מבנה התיקיות

ראו `CLAUDE.md` — מפת מפתחות מלאה של המודלים, השירותים, הרפוזיטוריז
והממשקים, כולל אופן העבודה על הפרויקט.
