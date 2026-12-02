"""מנוע העוזר — זיהוי כוונה ושליפת נתונים.

עקרון הפעולה (לב הדיוק):
כל כוונה צוברת ניקוד ממספר מקורות — מילות מפתח, משקל מילים נדירות,
וסוג השאלה (נתון מול הסבר). הכוונה בעלת הניקוד הגבוה ביותר מנצחת.
אם הניקוד נמוך מסף הביטחון — לא מנחשים. במקום זאת מחזירים בקשת הבהרה
עם אפשרויות מדויקות. כך נמנעות תשובות לא קשורות.
"""

from __future__ import annotations

import calendar
import re
from datetime import date

from services.system.AssistantKnowledgeService import (
    KNOWLEDGE,
    DATA_TRIGGERS,
    EXPLAIN_TRIGGERS,
    TIME_HINTS,
    get_topic,
)


# ==========================================================
# ספי ביטחון
# ==========================================================

MIN_CONFIDENCE = 4.5          # מתחת לזה — מבקשים הבהרה ולא מנחשים
CLEAR_WIN_MARGIN = 2.0        # פער מינימלי בין הכוונה המובילה לשנייה

# ניקוד לכוונת נתון: כל מילת תוכן בביטוי תורמת, ובנוסף יש חיזוק
# לביטוי ארוך (ככל שהוא ארוך יותר, הוא ספציפי יותר).
# הבסיס גבוה מסף הביטחון: ביטוי נתון אחד שהתאים במלואו הוא כבר
# סימן מספיק מפורש ("כמה הוצאתי", "מאיפה לקצץ") ואין צורך לשאול שוב.
_DATA_PHRASE_BASE = 5.0       # ניקוד התחלתי לביטוי שהתאים כולו
_DATA_WORD_BONUS = 1.0        # תוספת לכל מילת תוכן נוספת בביטוי


# ==========================================================
# נרמול טקסט עברי
# ==========================================================

_NIKUD = re.compile(r"[֑-ׇ]")
_GERSHAYIM = re.compile(r"[\"״']")
_NON_WORD = re.compile(r"[^\w\s֐-׿]+", re.UNICODE)
_MULTISPACE = re.compile(r"\s+")

# מילים נדירות — מוסיפות משקל גבוה לזיהוי
_RARE_BONUS = {
    "נטו": 3.0, "סטנדרטי": 3.0, "קפיצה": 3.0, "קפיצות": 3.0,
    "מגמה": 3.0, "מגמות": 3.0, "חומרה": 3.0, "ארנונה": 3.0,
    "התראה": 2.5, "התראות": 2.5, "חיוני": 2.5, "רצון": 1.5,
    "יתרה": 2.5, "יתרות": 2.5, "גירעון": 3.0, "דירוג": 2.5,
    "משכנתא": 3.0, "הלוואה": 2.5, "הלוואות": 2.5, "תדירות": 3.0,
    "חד-פעמית": 3.0, "חג": 2.5, "חגים": 2.5, "תנועות": 2.5,
}


def normalize(text: str) -> str:
    """מנקה את ההודעה: מסיר ניקוד, גרשיים, סימני פיסוק מכפיל רווחים."""
    text = _NIKUD.sub("", text or "")
    text = _GERSHAYIM.sub("", text)
    text = _NON_WORD.sub(" ", text)
    return _MULTISPACE.sub(" ", text).strip().lower()


def tokenize(text: str) -> list[str]:
    """מפרק למלים בודדות."""
    return [word for word in normalize(text).split(" ") if word]


# ==========================================================
# זיהוי סוג השאלה
# ==========================================================

def _has_trigger(text: str, triggers: list[str]) -> bool:
    """בודק אם אחת ממילות הביטוי מופיעה בהודעה.

    ההשוואה נעשית דרך _phrase_matches ולא בחיפוש מחרוזת חופשי, כדי
    שביטוי ייתפס גם כשהוא מופיע עם ה' הידיעה ("מה התקציב [ה]נטו שלי").
    """
    tokens = tokenize(text)
    normalized = normalize(text)
    return any(_phrase_matches(normalize(phrase), normalized, tokens) for phrase in triggers)


def wants_data(text: str) -> bool:
    """האם המשתמש מבקש נתון בפועל ('כמה הוצאתי') ולא הסבר מושגי."""
    return _has_trigger(text, DATA_TRIGGERS)


def wants_explanation(text: str) -> bool:
    """האם המשתמש מבקש הסבר מושגי ('מה זה...')."""
    return _has_trigger(text, EXPLAIN_TRIGGERS)


def detect_time_scope(text: str) -> str:
    """מזהה את טווח הזמן שהמשתמש התכוון אליו. ברירת מחדל: החודש הנוכחי."""
    normalized = normalize(text)
    for scope, phrases in TIME_HINTS.items():
        for phrase in phrases:
            if normalize(phrase) in normalized:
                return scope
    return "current"


def extract_amount(text: str) -> float | None:
    """מזהה סכום כסף שמופיע בהודעה.

    תומך בשלוש צורות שהמשתמש באמת כותב בהן:
    • מספר עם הפרדת אלפים — "200,000"
    • מספר ואחריו "אלף" — "200 אלף"  ⇒ 200,000
    • מספר ואחריו "מיליון" — "1.5 מיליון" ⇒ 1,500,000

    בלי התמיכה ב"אלף"/"מיליון", שאלה כמו "מתי אגיע ל-200 אלף?"
    הייתה מזוהה כבקשה להגיע ל-200 ש"ח בלבד — תשובה שגויה לחלוטין.
    """
    text = text or ""

    # "200 אלף" / "200 אלף שקל"
    match = re.search(r"(\d[\d,]*\.?\d*)\s*אלף", text)
    if match:
        try:
            return float(match.group(1).replace(",", "")) * 1000
        except ValueError:
            return None

    # "1.5 מיליון" / "2 מיליון"
    match = re.search(r"(\d[\d,]*\.?\d*)\s*מיליון", text)
    if match:
        try:
            return float(match.group(1).replace(",", "")) * 1_000_000
        except ValueError:
            return None

    # מספר רגיל. מדלגים על מספרים שהם חלק מתאריך ("2026") או גיל.
    match = re.search(r"(\d[\d,]*\.?\d*)", text)
    if not match:
        return None
    try:
        value = float(match.group(1).replace(",", ""))
    except ValueError:
        return None
    # סכום יעד ריאלי לחיסכון מתחיל באלף. מספר בודד קטן אינו סכום יעד.
    return value if value >= 1000 else None


# מילות "יעד" שהמשתמש מנסח איתן את השאלה. משמשות לחילוץ שם היעד
# מתוך המשפט החופשי — למשל "מתי אגיע לחיסכון של 200,000 לדירה?"
# ⇒ שם היעד המבוקש הוא "דירה".
_GOAL_NAME_HINTS = [
    "לדירה", "דירה", "לרכב", "רכב", "לריהוט", "ריהוט",
    "לחופשה", "חופשה", "נופש", "לחתונה", "חתונה",
    "לקרן חירום", "קרן חירום", "חירום", "לחירום",
    "ללימודים", "לימודים", "לעסק", "עסק", "לשדרוג", "שדרוג",
    "לשיפוץ", "שיפוץ", "לבית", "למשפחה", "לחתן", "לחתונה",
]


def extract_goal_name(text: str, known_goal_names: list[str] | None = None) -> str | None:
    """מזהה לאיזה יעד חיסכון המשתמש התכוון — מהשם או מהרמז בשאלה.

    שני שלבים:
    1. אם אחד משמות היעדים הקיימים מופיע בשאלה — זה היעד. זו התאמה
       ודאית, ולכן היא קודמת לכל.
    2. אחרת מחפשים רמז מהמילון ("לדירה", "לרכב") ומחזירים אותו —
       ה-pick_goal כבר ינסה להתאים אותו לשם כרטיס קיים.

    מחזיר None כשלא זוהה יעד — ואז המנוע מבקש הבהרה במקום לנחש.
    """
    normalized = normalize(text)

    for name in known_goal_names or []:
        if name and normalize(name) and normalize(name) in normalized:
            return name

    for hint in _GOAL_NAME_HINTS:
        if normalize(hint) in normalized:
            return hint
    return None


# מיליות שאינן נושא בפני עצמן. ביטוי שמכיל אותן (למשל "כמה כסף יש לי")
# נחשב כ"ביטוי מזיק": הוא מוסיף ניקוד לכל נושא אחר רק כי המשתמש אמר
# "שלי" או "מה" — בלי לשאול על אותו נושא. לכן הן מוצאות מהחישוב.
_KEYWORD_STOPWORDS = {
    "מה", "מהי", "איך", "כמה", "שלי", "שלנו", "שלו", "שלה",
    "יש", "לי", "לנו", "ליי", "אני", "הוא", "היא",
}


# ==========================================================
# מוספיות עבריות (ו', ה', ב', כ', ל', מ', ש')
# ==========================================================

# אותיות השימוש שנדבקות לתחילת המילה: "על המזון", "במזון", "למזון",
# "שהמזון". בלי טיפול בהן, המשתמש שכותב "במזון" מפסיד את זיהוי
# הקטגוריה, והמשתמש ששואל "כמה הוצאנו" לא מזוהה מפני שהמילה בהודעה
# היא "הוצאנו" והביטוי במילון הוא "הוצאנו" — אבל "ומה הוצאנו" לבדה
# כבר אינה נתפסת.
_PREFIX_LETTERS = "והבכלמשׁ"


# מילים שמתחילות באות שימוש אבל אינן מילה + מוספית — אין להסיר מהן
# כלום. אחרת "בית" היה הופך ל"ית", ו"למה" ל"מה".
_PREFIX_PROTECTED = {
    "למה", "לפי", "לכל", "לכם", "להם", "לכן", "לפני", "למידה", "למשל",
    "בין", "בלי", "בתוך", "בשביל", "בגלל", "בעד", "בערך", "בכל",
    "כמה", "כמו", "כאן", "כדי", "כלל", "כללי", "כרגע", "כבר",
    "מיד", "מכל", "מכלול", "מה", "מי", "מאוד", "מותר",
    "וגם", "הוא", "היא", "הם", "הן",
}


def _strip_prefix(token: str) -> str:
    """מסיר מוספיות עבריות מתחילת המילה, אחת או שתיים לכל היותר.

    "שבמזון" → "מזון", "והמזון" → "מזון", "למזון" → "מזון".
    לא נוגעים במילים מוגנות ("למה", "בין"), ובמילים קצרות מדי.
    """
    if token in _PREFIX_PROTECTED or len(token) <= 3:
        return token
    stripped = token
    removed = 0
    while removed < 2 and len(stripped) > 3 and stripped[0] in _PREFIX_LETTERS:
        stripped = stripped[1:]
        removed += 1
    return stripped


def stripped_tokens(tokens: list[str]) -> list[str]:
    """מחזיר את ההודעה גם בצורתה בלי מוספיות, למקרה שהביטוי לא נמצא.

    "כמה הוצאנו במזון" → "כמה הוצאנו מזון". משפחה בלבד — אין שינוי
    במילון; מחליף את הטוקנים לפני חיפוש נוסף.
    """
    return [_strip_prefix(token) for token in tokens]


_DEFINITE_ARTICLE = "ה"


# מיליות קישור שמותר לדלג עליהן כשמחפשים רצף של מילות מפתח בהודעה.
# למשל "כמה הוצאתי" אמור להיתפס גם ב"כמה הוצאתי *על* הסופר",
# אבל "תקציב סטנדרטי" לא אמור להיתפס ב"תקציב *הסטנדרטי למשפחה שלי*"
# סתם כי יש מילה זרה באמצע. לכן המיליות האלה מותרות לדילוג בלבד.
_LINKING_WORDS = {"על", "עם", "ב", "ל", "של", "את", "בשביל", "ליד", "אצל", "לגבי"}


def _same_word(token: str, word: str) -> bool:
    """האם המילה בהודעה היא אותה מילה של הביטוי, גם עם ה' הידיעה.

    "ההתראות" ו"התראות" הן אותה מילה מבחינת המשתמש. כך ביטוי
    "התראות" נתפס ב"תראה לי את ההתראות" — בלי להוסיף ידנית כל צורה
    מוטה למילון המילים.
    """
    if token == word:
        return True
    if token.startswith(_DEFINITE_ARTICLE) and token[len(_DEFINITE_ARTICLE):] == word:
        return True
    # "ו" החיבור: "ומזון" אמור להיתפס כ"מזון"
    if token.startswith("ו") and token[1:] == word:
        return True
    return False


def _keyword_covered(phrase: str, tokens: list[str]) -> bool:
    """האם כל מילות הביטוי מופיעות בהודעה ברצף — כשביניהן רק מיליות שירות.

    ההשוואה לפי מילים שלמות, ולא לפי חיפוש מחרוזת חופשי. ההבדל מהותי:

    א. "מזון וסופר" לא נתפס בתוך "מזון וסופרמרקט" — אלא רק כמילים שלמות.
    ב. "התקציב נטו" לא נתפס בתוך "התקציב הסטנדרטי למשפחה שלי" — כי
       "הסטנדרטי" ו"למשפחה" אינן מיליות שירות, ולכן הרצף נשבר.
    ג. לעומת זאת "כמה הוצאתי" נתפס בתוך "כמה הוצאתי על הסופר", כי "על"
       היא מילית שירות שמותר לדלג עליה.

    ה' הידיעה נבדקת בנפרד דרך _with_definite_article.
    """
    if not phrase or not tokens:
        return False

    words = phrase.split(" ")

    def matches_from(start: int) -> bool:
        """האם הביטוי מתחיל במקום ה-start שבטוקנים."""
        index = 0  # המילה שבה אנו נמצאים בתוך הביטוי
        for token in tokens[start:]:
            if _same_word(token, words[index]):
                index += 1
                if index == len(words):
                    return True
            elif token not in _LINKING_WORDS:
                # מילה שאינה שירות ואינה ממשיכה את הביטוי — הרצף נשבר
                return False
        return False

    # הביטוי נחפש בכל נקודת התחלה, ולא רק מראש ההודעה: "תראה לי את
    # ההתראות" מכיל את הביטוי "התראות" כשנייה השלישית, ואם נתחיל
    # תמיד מההתחלה — המילה "תראה" תשבור את הרצף והביטוי יוחמץ.
    for start in range(len(tokens)):
        if matches_from(start):
            return True
    return False


def _with_definite_article(phrase: str, tokens: list[str]) -> bool:
    """האם הביטוי מופיע בהודעה בצורת היוודע — 'התקציב הנטו' במקום 'תקציב נטו'.

    בודק את המילים בזה אחר זה: כל מילה חייבת להופיע ברצף, כשהמילה
    הראשונה יכולה לשאת ה' הידיעה. שאר המילים נבדקות גם עם ה' הידיעה.
    """
    words = phrase.split(" ")
    if not words or not tokens:
        return False
    for index, word in enumerate(words):
        expected = {word}
        if index > 0 or len(words) > 1:
            expected.add(_DEFINITE_ARTICLE + word)
        if not any(candidate in tokens for candidate in expected):
            return False
    return True


# מילים שהמשתמש אומר ביום-יום, ומיפויין לשם הקטגוריה הרשמי במערכת.
# למשל: "מזון וסופר" ⇒ "מזון וסופרמרקט". הזיהוי לפי הביטוי הארוך ביותר,
# כדי ש"בילויים ומסעדות" לא ייגרף סתם כ"בילויים".
CATEGORY_ALIASES: dict[str, list[str]] = {
    "שכירות / משכנתא": ["שכירות", "שכר דירה", "דירה", "משכנתא", "שכירות ומשכנתא",
                          "דיור", "שכר בית"],
    "מזון וסופרמרקט": ["מזון", "סופר", "סופרמרקט", "קניות מזון", "מזון וסופר",
                        "אוכל לבית", "אוכל", "קניות", "מצרכים", "מכולת",
                        "קניות שבועיות", "קניות בסופר", "הוצאות אוכל"],
    "חינוך וילדים": ["חינוך", "ילדים", "בית ספר", "גן", "צהרון", "חינוך וילדים",
                     "אוניברסיטה", "לימודים", "ספרים", "ציוד ללימודים", "חוגים"],
    "רכב ותחבורה": ["רכב", "תחבורה", "דלק", "אוטובוס", "נסיעות", "רכב ותחבורה",
                    "בנזין", "סולר", "מונית", "חניה", "תחבצ", "רכבות", "טסט"],
    "חשבונות חשמל ומים": ["חשבונות", "חשמל", "מים", "ארנונה", "גז", "ועד בית",
                            "חשבונות חשמל ומים", "חשבון חשמל", "תשלומי חשבונות"],
    "בריאות": ["בריאות", "רופא", "תרופות", "קופת חולים", "טיפולים",
               "ביטוח בריאות", "רופאים", "מרפאה", "שיניים", "רופא שיניים"],
    "בילויים ומסעדות": ["בילויים", "מסעדות", "מסעדה", "אוכל בחוץ", "פנאי", "יציאות",
                        "בילוי", "פיצה", "חומוסיה", "אירועים", "קולנוע"],
    "ביגוד והנעלה": ["ביגוד", "הנעלה", "בגדים", "נעליים", "קניות בגדים",
                     "הלבשה", "בגד", "נעל"],
    "צדקה ומעשרות": ["צדקה", "מעשרות", "מעשר", "תרומות", "חסדים", "תרומה",
                     "גמילות חסדים"],
    "מתנות ושמחות": ["מתנות", "שמחות", "מתנה", "חתונות", "בר מצווה",
                     "ברית", "אירועים משפחתיים", "פדיון הבן"],
    "חופשות ונופש": ["חופשות", "נופש", "חופשה", "טיולים", "טיול",
                     "קייטנה", "מלון", "בין הזמנים"],
    "חסכונות והשקעות": ["חסכונות", "השקעות", "השקעה", "חיסכון חודשי",
                        "חסכון", "כספת", "פקדון"],
    "הלוואות": ["הלוואות", "הלוואה", "החזר הלוואה", "החזרים", "החזר",
                "אשראי", "כרטיס אשראי"],
    "תקשורת ואינטרנט": ["תקשורת", "אינטרנט", "סלולר", "טלפון", "פלאפון",
                        "קו טלפון", "ווייפיי"],
    "הוצאות שונות": ["הוצאות שונות", "שונות", "אחר", "כללי"],
    "רהיטים וציוד לבית": ["רהיטים", "ציוד לבית", "רהיט", "כלי בית",
                          "מכשירי חשמל", "ספה", "מכונות"],
    "טיפוח ויופי": ["טיפוח", "יופי", "מספרה", "קוסמטיקה", "ספר",
                    "טיפוח אישי", "מוצרי טיפוח"],
}


# מילים כלליות מדי מכדי לזהות קטגוריה בעצמן. "הוצאות" מופיעה בשם
# הקטגוריה "הוצאות שונות", אבל המשתמש שמבקש "ההוצאות שלי" מתכוון
# לסך ההוצאות ולא לקטגוריה מסוימת. לכן מילים אלה אינן נכנסות למפה
# כמילה בודדת — רק כשהן חלק מהשם המלא.
_GENERIC_CATEGORY_WORDS = {
    "הוצאות", "הוצאה", "שונות", "שונה", "אחר", "אחרות",
    "תשלום", "תשלומים", "כללי", "כלליות",
}


def _match_alias_category(key: str, available: dict[str, str]) -> str | None:
    """מוצא לאיזו קטגוריה אמיתית של המשתמש שייך שם הקטגוריה שבמילון.

    ההתאמה בכמה שלבים, מהמדויק לרופף:
      1. שם זהה לחלוטין — "מזון וסופרמרקט".
      2. אותה קבוצת מילים — "שכירות / משכנתא" מול "שכירות ומשכנתא"
         (סימני הפיסוק הוסרו בנרמול, וה"/" הפך לרווח).
      3. שם קצר של קטגוריה אמיתית שמוכל כולו בשם המילון — "צדקה"
         מול "צדקה ומעשרות". כל מילות השם הקצר חייבות להופיע,
         וצריך להיות לפחות שם כזה שונה מהמפתח עצמו — כדי שמילון
         לא "ייגנוב" קטגוריה אחרת בהתאמת חלק.
    """
    key_norm = normalize(key)
    if key_norm in available:
        return available[key_norm]

    key_words = frozenset(key_norm.split(" "))
    for official_norm, official in available.items():
        if frozenset(official_norm.split(" ")) == key_words:
            return official

    key_set = set(key_words)
    best, best_len = None, 0
    for official_norm, official in available.items():
        words = official_norm.split(" ")
        if (
            len(words) >= 2
            and official_norm != key_norm
            and len(official_norm) > best_len
            and set(words) <= key_set
        ):
            best, best_len = official, len(official_norm)
    return best


def _alias_map(known_categories: list[str]) -> dict[str, str]:
    """בונה מפה מביטוי שהמשתמש אמר אל השם הרשמי של הקטגוריה.

    כולל שלושה סוגי ביטויים:
    • השם הרשמי עצמו ("מזון וסופרמרקט").
    • כל מילה בשם הרשמי ("סופרמרקט", "מזון") — לשאלה חלקית.
    • מילה נרדפת נפוצה מהמילון ("סופר", "שכר דירה") — רק אם אותה
      קטגוריה קיימת אצל המשתמש הזה. שם נרדף לא דורס שם רשמי של קטגוריה אחרת.
    """
    available: dict[str, str] = {}
    for name in known_categories:
        if name:
            available.setdefault(normalize(name), name)

    mapping: dict[str, str] = {}

    # 1. שמות רשמיים + מילותיהם הבודדות
    for official_norm, official in available.items():
        mapping.setdefault(official_norm, official)
        for word in official_norm.split(" "):
            if len(word) > 2 and word not in _GENERIC_CATEGORY_WORDS:
                mapping.setdefault(word, official)

    # 2. מילים נרדפות — רק כשהקטגוריה קיימת אצלנו ולא כשם של קטגוריה אחרת
    for official_norm, aliases in CATEGORY_ALIASES.items():
        official = _match_alias_category(official_norm, available)
        if not official:
            continue  # הקטגוריה לא קיימת אצל המשתמש הזה — לא ממציאים
        for alias in aliases:
            alias_norm = normalize(alias)
            if alias_norm and alias_norm not in available:
                mapping.setdefault(alias_norm, official)

    return mapping


def extract_category_hint(text: str, known_categories: list[str]) -> str | None:
    """מחפש איזו קטגוריה המשתמש הזכיר, בשפה שבה הוא מדבר.

    מתאים גם לשם הרשמי ("מזון וסופרמרקט") וגם למילה נרדפת נפוצה
    ("מזון וסופר", "סופר"). כשכמה קטגוריות מתאימות — נבחרת זו שהביטוי
    שלה ארוך ומדויק יותר, כדי לא לקחת "בילויים" כשנאמר "בילויים ומסעדות".
    """
    normalized = normalize(text)
    tokens = tokenize(text)
    mapping = _alias_map(known_categories)

    best, best_len = None, 0
    for phrase, official in mapping.items():
        if not phrase:
            continue
        if _phrase_matches(phrase, normalized, tokens) and len(phrase) > best_len:
            best, best_len = official, len(phrase)
    return best



# ==========================================================
# ניקוד כוונות
# ==========================================================

def _score_topic(topic_id: str, topic: dict, tokens: list[str], normalized: str) -> float:
    """מחשב ציון התאמה בין ההודעה לנושא בודד.

    שתי דרכים לצבור ניקוד:
    • ביטוי שלם שמופיע בהודעה — ניקוד גבוה (ספציפי).
    • מילים בודדות מתוך מילות המפתח — ניקוד קטן לכל מילה.
    כך "תקציב נטו" שוקל יותר מ"נטו" לבד, ומילה בודדת נדירה
    כמו "נטו" או "התראות" נותנת חיזוק אבל לא מספיקה לבדה.
    """
    score = 0.0
    keywords_norm = [normalize(k) for k in topic["keywords"]]
    keywords_norm = [k for k in keywords_norm if k]

    # ביטוי המורכב כולו ממיליות שירות ("כמה כסף יש לי") אינו מעיד על הנושא.
    # הוא היה מוסיף ניקוד לכל נושא אחר סתם כי המשתמש אמר "שלי", ולכן
    # מדורג נמוך במיוחד ואינו נחשב התאמה.
    stop = _KEYWORD_STOPWORDS

    # ביטוי שלם שמופיע בהודעה — ניקוד גבוה (ספציפי).
    # חיזוק ממילים בודדות — כל מילת מפתח שמופיעה כמילה שלמה בהודעה.
    token_set = set(tokens)
    matched_words: set[str] = set()

    for keyword_norm in keywords_norm:
        words = keyword_norm.split(" ")
        is_match = _phrase_matches(keyword_norm, normalized, tokens)
        content_words = [word for word in words if word not in stop]

        if is_match:
            if content_words:
                score += 2.0 + (len(words) - 1) * 1.5
            else:
                score += 0.25   # ביטוי שירות בלבד — כמעט לא נספר

        # מילות בודדות: רק מילות תוכן נצברות, וביטוי שירות לא "תורם" אותן
        if content_words or not is_match:
            for word in words:
                if len(word) > 2 and word in token_set and word not in stop:
                    matched_words.add(word)

    for word in matched_words:
        score += 1.0 + _RARE_BONUS.get(word, 0.0)

    # בונוס קטן אם רוב מילות הכותרת מופיעות בהודעה
    title_words = [w for w in normalize(topic["title"]).split(" ") if len(w) > 2]
    if title_words and sum(1 for w in title_words if w in normalized) >= max(1, len(title_words) - 1):
        score += 1.5
    return score


def rank_topics(text: str) -> list[tuple[str, float]]:
    """מדרג את כל הנושאים לפי מידת ההתאמה, מהגבוה לנמוך."""
    normalized = normalize(text)
    tokens = tokenize(text)
    ranked = [
        (topic_id, _score_topic(topic_id, topic, tokens, normalized))
        for topic_id, topic in KNOWLEDGE.items()
    ]
    ranked.sort(key=lambda pair: pair[1], reverse=True)
    return ranked


# ==========================================================
# מיפוי כוונות נתונים
# ==========================================================

# כל כוונת נתון: מזהה, מילות מפתח, והנתון שהיא שולפת
DATA_INTENTS = [
    {
        "id": "data_expenses_by_category",
        "keywords": ["כמה הוצאנו", "מה הוצאנו", "הוצאנו החודש", "הוצאתנו",
                     "כמה יצא לנו", "מה יצא לנו", "לאן הולך הכסף", "להיכן הולך הכסף",
                     "לאן הולכות ההוצאות", "על מה יוצא הכסף",
                     "כמה הוציאה", "כמה הוציאו", "הוציאו החודש",
                     "כמה הוצאתי", "כמה הוצאת", "כמה בזבזתי", "כמה בזבזת", "הוצאות לפי קטגוריה",
                     "על מה הוצאתי", "הוצאות החודש", "מה הוצאותיי", "הוצאותיי",
                     "כמה הוצאות", "מה ההוצאות שלי", "הוצאות בחודש", "על מה יצא לי",
                     "כמה הוצאות היו", "הוצאות היו לי", "אילו הוצאות", "מה היו ההוצאות",
                     "כמה שילמתי", "מה הוצאתי", "תראה לי הוצאות", "מה קורה בחודש",
                     "מה קרה בחודש", "מה היה בחודש", "מה קורה בהוצאות", "מה עם ההוצאות",
                     "כמה יצא לי", "כמה יצא", "מה יצא לי", "יצא לי על"],
        "needs": "category_or_all",
    },
    {
        "id": "data_income_total",
        "keywords": ["כמה הרווחתי", "מה הרווחתי", "כמה הרווחתי החודש", "כמה הכנסתי",
                     "מה ההכנסה שלי", "מה ההכנסות שלי", "מה ההכנסות", "סך ההכנסות",
                     "סה\"כ הכנסות", "כמה נכנס לי", "מה נכנס לי", "כמה הכנסות יש לי",
                     "כמה הכנסות", "הרווחתי", "הכנסתי"],
        "needs": "period",
    },
    {
        "id": "data_net_budget",
        "keywords": ["תקציב נטו", "מה התקציב נטו", "התקציב נטו", "כמה נשאר לי", "כמה נשאר",
                     "כמה כסף נשאר", "כמה כסף נשאר לי", "כמה כסף יש לי פנוי",
                     "כסף פנוי", "יתרה חודשית", "מה התקציב שלי", "כמה יש לי החודש",
                     "מה נשאר לי", "כמה פנוי", "יתרה פנויה", "מה היתרה שלי"],
        "needs": "period",
    },
    {
        "id": "data_overview",
        "keywords": ["מה המצב שלי", "איך המצב שלי", "מה המצב", "איך המצב",
                     "מה איתי", "מה קורה איתי", "תן לי תמונת מצב", "תמונת מצב",
                     "סקירה כללית", "מה הסיכום שלי", "סיכום חודשי",
                     "איך אני נראה", "מה הולך איתי"],
        "needs": "period",
    },
    {
        "id": "data_stress",
        "keywords": ["ציון לחץ", "מה הציון שלי", "לחץ פיננסי", "ציון פיננסי",
                     "איך המצב הכספי", "מה מצבי הפיננסי",
                     "מה מצב החשבון", "איך אני מסתדר כספית",
                     "מה מצבי הכספי", "מה המצב הכספי שלי", "מה מצבי הכלכלי",
                     "איך מצבי הכספי", "מה מצב החשבון שלי כספית",
                     "מה ציון הלחץ שלי", "כמה הלחץ שלי"],
        "needs": "period",
    },
    {
        "id": "data_alerts",
        "keywords": ["התראות", "האם יש התראות", "יש לי התראות", "מה ההתראות",
                     "אזהרות", "מה מפריע", "מה דחוף", "חרגתי", "חריגות",
                     "מה צריך לבדוק"],
        "needs": "period",
    },
    {
        "id": "data_savings",
        "keywords": ["כמה יש לי בחיסכון", "סך החיסכון", "היעדים שלי", "יעדי החיסכון",
                     "כמה חסכתי", "יתרת חיסכון", "החיסכון שלי", "מה החיסכון שלי",
                     "כמה צברתי בחיסכון", "מה היעדים שלי"],
        "needs": "none",
    },
    {
        "id": "data_savings_forecast",
        "keywords": ["כמה זמן ייקח", "כמה זמן יקח", "מתי אגיע", "מתי נגיע",
                     "מתי אגיע ליעד", "מתי אגיע לחיסכון", "כמה זמן עד",
                     "כמה זמן עוד", "מתי יהיה לי", "מתי תהיה לי",
                     "כמה חודשים עד", "כמה חודשים עוד", "מתי אצליח לחסוך",
                     "מתי אחסוך", "כמה זמן לחסוך", "מתי אגיע לסכום",
                     "תוך כמה זמן", "כמה זמן לוקח", "מתי אגיע ל", "עוד כמה זמן"],
        "needs": "none",
    },
    {
        "id": "data_standard_budget",
        "keywords": ["תקציב סטנדרטי", "מה מומלץ לי", "כמה אמור להוציא", "התקציב המומלץ",
                     "מה הסטנדרט", "מה התקציב המומלץ", "מה מומלץ להוציא", "תקציב מומלץ",
                     "מה הסטנדרט למשפחה", "תקציב מומלץ למשפחה", "מה אמור להוציא",
                     "כמה אמורים להוציא", "מה הסכום המומלץ", "כמה ראוי להוציא",
                     "כמה מומלץ להוציא"],
        "needs": "none",
    },
    {
        "id": "data_cut_ranking",
        "keywords": ["מאיפה לקצץ", "מה לקצץ", "מה כדאי לקצץ", "דירוג לקיצוץ",
                     "איך לחסוך", "איפה לחסוך", "מאיפה כדאי לי לקצץ", "איפה כדאי לחסוך",
                     "המלצות לקיצוץ", "על מה לקצץ", "מה אפשר לקצץ", "מאיפה כדאי לחסוך",
                     "אני יכול לחסוך", "אפשר לחסוך", "היכן לחסוך", "איפה אני יכול לחסוך"],
        "needs": "period",
    },
]


def _phrase_matches(phrase: str, normalized: str, tokens: list[str]) -> bool:
    """האם הביטוי מופיע בהודעה — ולא במקרה בתוך מילה אחרת.

    ההשוואה נעשית לפי מילים שלמות ולא לפי חיפוש מחרוזת חופשי, משני טעמים:

    א. חיפוש מחרוזת נתפס בתוך מילה אחרת — "פנוי" היה נתפס בתוך "פנויה",
       וגרם לניקוד שווא של כוונת נתון שאינה קשורה לשאלה.

    ב. רצף מילים מדויק — הביטוי חייב להופיע ברצף בהודעה. ביטוי כמו
       "מה התקציב שלי" לא יתפוס את "מה התקציב הסטנדרטי למשפחה שלי",
       שבה יש מילים זרות באמצע. זה מונע ניקוד "גנוב" של נושא אחר.

    הביטוי עצמו נבדק גם בצורתו הרגילה וגם בהטיה עם ה' הידיעה
    ("תקציב נטו" → "התקציב הנטו").
    """
    if not phrase:
        return False
    if _keyword_covered(phrase, tokens):
        return True
    if _with_definite_article(phrase, tokens):
        return True
    # ניסיון שני — בלי מוספיות: "במזון" ו"על המזון" נתפסים כ"מזון".
    bare = stripped_tokens(tokens)
    if bare != tokens:
        return _keyword_covered(phrase, bare) or _with_definite_article(phrase, bare)
    return False


def _score_data_intent(intent: dict, text: str) -> float:
    normalized = normalize(text)
    keywords_norm = [normalize(k) for k in intent["keywords"]]
    keywords_norm = [k for k in keywords_norm if k]

    score = 0.0
    tokens = tokenize(text)
    token_set = set(tokens)
    for keyword_norm in keywords_norm:
        if not _phrase_matches(keyword_norm, normalized, tokens):
            continue
        # מילות תוכן בביטוי שהתאים. כל מילה מוסיפה לניקוד, כך שביטוי
        # ארוך וספציפי ("מה התקציב הסטנדרטי") גובר על ביטוי קצר.
        content = [w for w in keyword_norm.split(" ") if w not in _KEYWORD_STOPWORDS]
        if not content:
            # ביטוי שכולו מיליות שירות אינו מעיד על כוונת נתון מסוימת
            continue
        score += _DATA_PHRASE_BASE + (len(content) - 1) * _DATA_WORD_BONUS
        # חיזוק נוסף: מילות הביטוי שמופיעות בהודעה כמילים שלמות
        score += 0.5 * sum(1 for w in content if w in token_set)
    return score


def rank_data_intents(text: str) -> list[tuple[str, float]]:
    ranked = [(intent["id"], _score_data_intent(intent, text)) for intent in DATA_INTENTS]
    ranked.sort(key=lambda pair: pair[1], reverse=True)
    return ranked


def get_data_intent(intent_id: str) -> dict | None:
    for intent in DATA_INTENTS:
        if intent["id"] == intent_id:
            return intent
    return None


# איזו כוונת נתון עוסקת באותו עניין של איזה נושא הסבר.
# משמש להכרעת שוויון: "מה התקציב נטו שלי?" — נתון ולא הסבר.
_DATA_TOPIC_PAIRS = {
    "data_net_budget": {"net_budget"},
    "data_income_total": {"incomes", "net_budget"},
    "data_expenses_by_category": {"expenses", "categories", "transactions"},
    "data_overview": {"stress_score", "health_bands", "net_budget", "categories"},
    "data_stress": {"stress_score", "health_bands"},
    "data_alerts": {"alerts", "alert_severity"},
    "data_savings": {"savings", "savings_balance"},
    "data_savings_forecast": {"savings", "savings_balance", "one_time_expense"},
    "data_standard_budget": {"standard_budget"},
    "data_cut_ranking": {"cut_ranking", "cut_allocation", "importance_score"},
}


def _same_subject(topic_id: str | None, intent_id: str | None) -> bool:
    """האם הנושא שהמשתמש שאל עליו קשור לכוונת הנתון שזוהתה.

    הדוגמה שממחישה: "מה התקציב הסטנדרטי למשפחה שלי?" נשאל על הנושא
    standard_budget. כוונת הנתון המתאימה לו היא data_standard_budget,
    ולכן שני הצדדים עוסקים באותו עניין — גם אם ניקוד הביטויים של
    כוונת נתון אחרת יצא גבוה יותר בגלל מילות שימוש.
    """
    if not topic_id or not intent_id:
        return False
    return topic_id in _DATA_TOPIC_PAIRS.get(intent_id, set())


def _preference_boost(text: str, scope: str = "current") -> dict[str, float]:
    """מזהה מה המשתמש בחר כנושא ההודעה, ונותן לו משקל עודף בהכרעה.

    הסיבה: מילות שימוש בהודעה ("למשפחה שלי", "כמה", "יש") מזכות לפעמים
    נושא אחר לגמרי בניקוד גבוה. לכן, בנוסף לניקוד הכללי, בודקים מהו
    הנושא שהמשתמש באמת נקב בו — למשל "התקציב הסטנדרטי" בהודעה
    "מה התקציב הסטנדרטי למשפחה שלי?" — ומוסיפים לו משקל מכריע.

    ההשוואה נעשית מול *נושאים* (KNOWLEDGE) ולא מול כוונות נתון:
    ברגע שמוכרע שמדובר בשאלה על נושא מסוים, כברירת מחדל עונים
    בהסבר אם אין בקשה מפורשת לנתון; אבל אם אותו נושא הוא "בעל נתון"
    (כמו standard_budget) — עונים בנתון.

    מחזיר מילון: מזהה → תוספת ניקוד.
    """
    normalized = normalize(text)
    tokens = tokenize(text)
    boosts: dict[str, float] = {}

    for topic_id, topic in KNOWLEDGE.items():
        if _topic_explicitly_named(normalized, tokens, topic_id, topic):
            boosts[topic_id] = boosts.get(topic_id, 0.0) + 4.0
    return boosts


def _topic_explicitly_named(
    normalized: str, tokens: list[str], topic_id: str, topic: dict
) -> bool:
    """האם המשתמש נקב בשם הנושא הזה במפורש בהודעה."""
    candidates: list[str] = [topic["title"]]
    candidates.extend(topic.get("keywords", []))

    for candidate in candidates:
        phrase = normalize(candidate)
        if _phrase_matches(phrase, normalized, tokens):
            return True
    return False


# ==========================================================
# החלטה מרכזית
# ==========================================================

def classify(
    text: str,
    known_categories: list[str] | None = None,
    known_goal_names: list[str] | None = None,
) -> dict:
    """מסווג את ההודעה ומחזיר החלטה מובנית.

    מחזיר:
    {
        "kind": "data" | "explain" | "clarify",
        "intent_id": str | None,
        "topic_id": str | None,
        "scope": "current" | "previous" | "last_3" | "last_year",
        "confidence": float,
        "category_hint": str | None — שם הקטגוריה שהמשתמש שאל עליה, אם זוהתה
        "goal_name": str | None — שם יעד החיסכון שהמשתמש שאל עליו, אם זוהה
        "amount": float | None — סכום שהוזכר בהודעה ("200,000", "200 אלף")
        "alternatives": [{"id", "title"}] — אפשרויות כשלא בטוחים
    }

    דרך ההכרעה — לפי סדר עדיפויות מפורש, בלי ניחושים:
      1. סימן מפורש להסבר ("מה זה…") בלי סימן לנתון  → הסבר.
      2. סימן מפורש לנתון ("כמה הוצאתי…") בלי סימן להסבר → נתון.
      3. סימן מפורש לנתון וגם נושא הסבר מנצח בפער ברור → הסבר
         (כמו "מה מומלץ לי" — מילת נתון, אבל השאלה מתכוונת לנושא).
      4. אין סימן מפורש, או שיש לשניהם → מי שצבר ניקוד גבוה יותר,
         ובתנאי שיש פער ברור. אחרת → בקשת הבהרה.
    """
    scope = detect_time_scope(text)
    data_scores = rank_data_intents(text)
    topic_scores = rank_topics(text)

    # אם המשתמש נקב בשם קטגוריה ("על מזון וסופר") — שומרים אותה בהחלטה,
    # כדי שהתשובה תעסוק בקטגוריה שנשאלה ולא בכלל ההוצאות.
    category_hint = extract_category_hint(text, known_categories or [])

    # יעד חיסכון וסכום — לשאלות תחזית ("מתי אגיע ל-200 אלף לדירה?").
    # הסכום מחולץ תמיד, גם כשהוא נשמע כמו מספר "רגיל" בשאלה.
    goal_name = extract_goal_name(text, known_goal_names)
    amount = extract_amount(text)

    asks_data = wants_data(text)
    asks_explain = wants_explanation(text)

    # המרוץ מתנהל בין המועמד הרלוונטי ביותר מצד הנתונים לבין המועמד
    # הרלוונטי ביותר מצד ההסברים — ולא בין הראשונים ברשימה הגולמית.
    #
    # הסיבה: כשהמשתמש מזכיר קטגוריה ("תקציב סטנדרטי"), מילות השימוש
    # בהודעה ("למשפחה שלי", "מה") מזכות נושאים אחרים לגמרי בניקוד גבוה
    # והנושא האמיתי נדחק. לכן לפני ההכרעה מדרגים מחדש לפי מידת ההתאמה
    # לזמן ולנושא שהמשתמש באמת שאל עליו.
    rank_boost = _preference_boost(text, scope)

    data_scores = sorted(
        ((intent_id, score + rank_boost.get(intent_id, 0.0)) for intent_id, score in data_scores),
        key=lambda pair: pair[1],
        reverse=True,
    )
    topic_scores = sorted(
        ((topic_id, score + rank_boost.get(topic_id, 0.0)) for topic_id, score in topic_scores),
        key=lambda pair: pair[1],
        reverse=True,
    )

    best_data_id, best_data = data_scores[0] if data_scores else (None, 0.0)
    best_topic_id, best_topic = topic_scores[0] if topic_scores else (None, 0.0)

    # מי מוביל, ובאיזה פער
    topic_leads = best_topic - best_data
    data_leads = best_data - best_topic

    # --- 1. שאלה מושגית מפורשת ---
    if asks_explain and not asks_data:
        if best_topic >= MIN_CONFIDENCE:
            return _explain_result(best_topic_id, best_topic, topic_scores, scope, text)
        return _clarify_result(topic_scores, "הסבר")

    # --- 2. בקשת נתון מפורשת ---
    if asks_data and not asks_explain:
        # יש כוונת נתון וגם נושא הסבר חזק. מי מהם באמת התכוון המשתמש?
        #
        # שתי דרכי הכרעה, לפי סדר:
        #   א. "אותו עניין": כוונת הנתון והנושא עוסקים באותו תחום
        #      ("מה התקציב נטו שלי?" → net_budget מול data_net_budget).
        #      כאן בקשת הנתון גוברת תמיד, כי המשתמש ביקש מספר במפורש.
        #      זה גם מה שפותר את המקרה שבו מילות הביטוי מזכות נושא אחר
        #      בניקוד גבוה רק בגלל מילות שימוש ("למשפחה שלי") — למשל
        #      "מה התקציב הסטנדרטי למשפחה שלי?" סבלה מניקוד גנוב של net_budget.
        #   ב. אחרת — נושא ההסבר מנצח רק בפער ברור, אחרת הנתון מנצח בפער ברור,
        #      ואם אין פער ברור כלל — מבקשים הבהרה ולא מנחשים.
        same_subject = _same_subject(best_topic_id, best_data_id)
        if best_data >= MIN_CONFIDENCE and same_subject:
            return _data_result(best_data_id, best_data, scope, category_hint, goal_name, amount)

        # שאלת תחזית שבה זוהה יעד בשמו ("מתי אגיע לקרן חירום?") — אין כאן
        # תחרות אמיתית. שם היעד עשוי לחפוף למילות נושא הסבר ("קרן חירום"
        # מופיע בהסבר על חיסכון), ואז ההסבר "גונב" ניקוד ומוביל לבקשת הבהרה
        # מיותרת. זיהוי מפורש של יעד + כוונת תחזית = בקשת נתון, החלטית.
        if (
            best_data_id == "data_savings_forecast"
            and goal_name
            and best_data >= MIN_CONFIDENCE
        ):
            return _data_result(best_data_id, best_data, scope, category_hint, goal_name, amount)

        if best_topic >= MIN_CONFIDENCE and topic_leads >= CLEAR_WIN_MARGIN:
            return _explain_result(best_topic_id, best_topic, topic_scores, scope, text)
        if best_data >= MIN_CONFIDENCE and data_leads >= CLEAR_WIN_MARGIN:
            return _data_result(best_data_id, best_data, scope, category_hint, goal_name, amount)
        # המשתמש ביקש נתון במפורש וגם נקב בקטגוריה ("כמה יצא לי על אוכל
        # לבית?") — אבל אף ביטוי של כוונת נתון לא נתפס, כי השאלה מנוסחת
        # במילים חופשיות. במקרה כזה הכוונה ברורה: הוצאות בקטגוריה הזו.
        # אין כאן ניחוש — שני הסימנים (בקשת נתון + שם קטגוריה) מפורשים.
        if category_hint:
            return _data_result(
                "data_expenses_by_category", MIN_CONFIDENCE, scope, category_hint
            )
        # יש מועמד, אבל הפער קטן — לא מנחשים
        return _clarify_result(topic_scores, "נתון", data_scores=data_scores)

    # --- 3. אין סימן מפורש — דורשים פער ברור, אחרת מבקשים הבהרה ---
    if best_data >= MIN_CONFIDENCE and data_leads >= CLEAR_WIN_MARGIN:
        return _data_result(best_data_id, best_data, scope, category_hint, goal_name, amount)
    if best_topic >= MIN_CONFIDENCE and topic_leads >= CLEAR_WIN_MARGIN:
        return _explain_result(best_topic_id, best_topic, topic_scores, scope, text)

    return _clarify_result(topic_scores, None, data_scores=data_scores)


def _data_result(
    intent_id: str,
    score: float,
    scope: str,
    category_hint: str | None = None,
    goal_name: str | None = None,
    amount: float | None = None,
) -> dict:
    return {
        "kind": "data",
        "intent_id": intent_id,
        "topic_id": None,
        "scope": scope,
        "confidence": round(score, 2),
        "category_hint": category_hint,
        "goal_name": goal_name,
        "amount": amount,
        "alternatives": [],
    }


def _explain_result(topic_id: str, score: float, topic_scores: list, scope: str, text: str) -> dict:
    return {
        "kind": "explain",
        "intent_id": None,
        "topic_id": topic_id,
        "scope": scope,
        "confidence": round(score, 2),
        "category_hint": None,
        "alternatives": _top_alternatives(topic_scores, exclude=topic_id),
    }


def _clarify_result(topic_scores: list, hint: str | None, data_scores: list | None = None) -> dict:
    """לא בטוחים — מחזירים אפשרויות מדויקות לבחירה במקום לנחש."""
    options: list[dict] = []
    seen_titles: set[str] = set()

    def add(option_id: str, title: str) -> None:
        key = title.strip()
        if key and key not in seen_titles:
            seen_titles.add(key)
            options.append({"id": option_id, "title": title})

    for topic_id, score in topic_scores[:4]:
        if score > MIN_CONFIDENCE:
            add(topic_id, KNOWLEDGE[topic_id]["title"])

    # אם היה מועמד לנתון עם ניקוד — מצרפים גם אותו כאפשרות לבחירה
    for intent_id, score in (data_scores or [])[:2]:
        if score > MIN_CONFIDENCE:
            intent = get_data_intent(intent_id)
            if intent:
                add(intent_id, intent["keywords"][0])

    return {
        "kind": "clarify",
        "intent_id": None,
        "topic_id": None,
        "scope": "current",
        "confidence": 0.0,
        "hint": hint,
        "alternatives": options[:4],
    }


def _top_alternatives(topic_scores: list, exclude: str, limit: int = 3) -> list[dict]:
    return [
        {"id": topic_id, "title": KNOWLEDGE[topic_id]["title"]}
        for topic_id, score in topic_scores
        if score > 3.0 and topic_id != exclude
    ][:limit]


# ==========================================================
# ניסוח תשובות
# ==========================================================

HE_MONTHS = [
    "ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני",
    "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר",
]


def money(amount: float) -> str:
    """מעצב סכום בשקלים עם הפרדת אלפים.

    עיגול חצי כלפי מעלה ולא round() של פייתון, שמעגל 2.5 ל-2 (לזוגי).
    המשתמש רואה 2.5 ש"ח כ-3 ש"ח, לא כ-2.
    """
    value = amount or 0
    rounded = int(value + 0.5) if value >= 0 else -int(-value + 0.5)
    return f"{rounded:,} ש\"ח"


def month_label(year: int, month: int) -> str:
    if 1 <= month <= 12:
        return f"{HE_MONTHS[month - 1]} {year}"
    return f"{month}/{year}"


def _add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    """מזיז (שנה, חודש) ב-delta חודשים, כולל מעבר שנה."""
    index = (year * 12 + (month - 1)) + delta
    return index // 12, index % 12 + 1


def period_start(scope: str, today: date | None = None) -> date:
    """היום הראשון של טווח הזמן — לתחילת החודש הראשון שבטווח."""
    today = today or date.today()
    offsets = {"previous": -1, "last_3": -2, "last_year": -11}
    year, month = _add_months(today.year, today.month, offsets.get(scope, 0))
    return date(year, month, 1)


def period_months(scope: str, today: date | None = None) -> list[tuple[int, int]]:
    """כל החודשים (שנה, חודש) בטווח, מהראשון לאחרון."""
    today = today or date.today()
    start_year, start_month = (period_start(scope, today).year,
                               period_start(scope, today).month)
    end_year, end_month = today.year, today.month
    index_start = start_year * 12 + start_month - 1
    index_end = end_year * 12 + end_month - 1
    return [(index // 12, index % 12 + 1) for index in range(index_start, index_end + 1)]


def period_end(scope: str, today: date | None = None) -> date:
    """היום האחרון של טווח הזמן.

    "חודש שעבר" ו"שלושת החודשים האחרונים" שנגמרו בחודש שעבר —
    החודש השלם עד יומו האחרון. "החודש" ו"השנה האחרונה" — עד היום.
    """
    today = today or date.today()
    if scope == "previous":
        year, month = _add_months(today.year, today.month, -1)
        return date(year, month, calendar.monthrange(year, month)[1])
    return today


def period_range(scope: str, today: date | None = None) -> tuple[date, date]:
    """תחילת וסוף הטווח בפועל.

    "החודש" — מתחילת החודש עד היום (חודש עתידי לא נכלל בנתונים).
    "חודש שעבר" — החודש השלם. "השנה האחרונה" — 12 חודשים שאחורה,
    כולל החודש הנוכחי; **אינה** שנה קלנדרית (ינואר עד דצמבר).
    """
    return period_start(scope, today), period_end(scope, today)


def resolve_period(scope: str, today: date | None = None) -> tuple[int, int]:
    """החודש האחרון בטווח — שנה וחודש.

    לתקציב ולדוחות חודשיים משתמשים בחודש הנוכחי ("החודש" → החודש
    הזה, "חודש שעבר" → הקודם, "שנה האחרונה" → גם החודש הזה, כי הוא
    האחרון בטווח). סכימה על שנים שלמות — דרך period_months.
    """
    today = today or date.today()
    year, month = today.year, today.month
    if scope == "previous":
        year, month = _add_months(year, month, -1)
    elif scope == "last_3":
        year, month = _add_months(year, month, -2)
    return year, month


def explain_answer(topic_id: str) -> str:
    """מנסח תשובת הסבר ממוקדת."""
    topic = get_topic(topic_id)
    if not topic:
        return "לא הצלחתי למצוא את הנושא. אפשר לנסח שוב?"
    return f"**{topic['title']}**\n\n{topic['answer']}"


def clarify_answer(result: dict, category_names: list[str] | None = None) -> str:
    """מנסח בקשת הבהרה עם אפשרויות — במקום תשובה כללית."""
    options = result.get("alternatives") or []
    if not options and category_names:
        preview = ", ".join(category_names[:6])
        return (
            "לא הצלחתי להבין בדיוק למה התכוונת. אפשר לשאול אותי למשל:\n"
            "• כמה הוצאתי החודש?\n"
            "• מה התקציב הנטו שלי?\n"
            "• מאיפה כדאי לי לקצץ?\n\n"
            f"אפשר גם לשאול על קטגוריה מסוימת: {preview}"
        )
    if options:
        lines = "\n".join(f"• {item['title']}" for item in options)
        return (
            "רוצה לוודא שהבנתי נכון — על מה מהבאים שאלת?\n\n"
            f"{lines}\n\n"
            "אפשר לנסח שוב בצורה ממוקדת, למשל: \"מה זה ציון לחץ פיננסי?\""
        )
    return (
        "לא הצלחתי להבין בדיוק למה התכוונת. נסי לנסח שוב, למשל:\n"
        "• כמה הוצאתי על מזון וסופר?\n"
        "• מה התקציב הנטו שלי?\n"
        "• מה זה ציון לחץ פיננסי?"
    )
