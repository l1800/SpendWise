"""טיפול שגיאות מרכזי + לוג.

הקלט (ValidationError, JSON פגום, IntegrityError) מוחזר ללקוח עם הודעה
ברורה בעברית. כל שגיאה אחרת נרשמת בלוג עם מזהה קצר, והלקוח מקבל רק את
המזהה — בלי פרטי מסד, בלי נתיבי קבצים ובלי טקסט חריגה פנימי.
"""
import logging
import uuid

from flask import Flask, jsonify, request
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.exceptions import HTTPException

logger = logging.getLogger("spendwise")


def _error(message, status, extra=None):
    body = {"success": False, "error": message, "message": message}
    if extra:
        body.update(extra)
    return jsonify(body), status


def register_error_handlers(app: Flask):
    @app.errorhandler(ValidationError)
    def _validation(error):  # noqa: ARG001 — הפרטים אינם נשלחים ללקוח
        return _error("הנתונים שנשלחו אינם תקינים", 400)

    @app.errorhandler(IntegrityError)
    def _integrity(error):
        logger.warning("IntegrityError %s %s: %s", request.method, request.path, error.orig)
        return _error("הפעולה מתנגשת עם נתון קיים", 409)

    @app.errorhandler(SQLAlchemyError)
    def _db_error(error):
        reference = uuid.uuid4().hex[:12]
        logger.exception("DB error [%s] %s %s", reference, request.method, request.path)
        return _error("אירעה שגיאה בגישה לנתונים. נסו שוב.", 500, {"reference": reference})

    @app.errorhandler(HTTPException)
    def _http(error):
        if error.code and error.code < 500:
            return _error(error.description or "הבקשה נכשלה", error.code)
        reference = uuid.uuid4().hex[:12]
        logger.exception("HTTP error [%s] %s %s", reference, request.method, request.path)
        return _error("אירעה שגיאה בעיבוד הבקשה. נסו שוב.", 500, {"reference": reference})

    @app.errorhandler(Exception)
    def _unexpected(error):
        reference = uuid.uuid4().hex[:12]
        logger.exception("Unhandled error [%s] %s %s", reference, request.method, request.path)
        return _error("אירעה שגיאה בלתי צפויה. נסו שוב.", 500, {"reference": reference})

    @app.after_request
    def _log_request(response):
        # רק כתיבה ללוג; לא משנים את התגובה.
        if response.status_code >= 500:
            logger.error("%s %s → %s", request.method, request.path, response.status_code)
        return response
