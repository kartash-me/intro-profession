import re
from datetime import timedelta
from importlib import import_module
from os import getenv
from secrets import compare_digest, token_urlsafe

from flask import Flask, jsonify, render_template, request, session
from werkzeug.exceptions import HTTPException

from loginom import ServiceError, check_user_id

rules = import_module("business-rules")


def create_app(test_config=None):
    app = Flask(__name__)
    on_amvera = getenv("AMVERA") == "1"
    secret_key = getenv("SECRET_KEY")
    app.config.from_mapping(
        SECRET_KEY=secret_key if on_amvera else secret_key or token_urlsafe(32),
        SESSION_COOKIE_NAME="instacart_session",
        SESSION_COOKIE_SECURE=on_amvera,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=1),
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if test_config is not None:
        app.config.update(test_config)
    if not app.secret_key:
        raise RuntimeError("Укажите SECRET_KEY в секретах Amvera.")

    def page(status=200, **details):
        if "csrf_token" not in session:
            session["csrf_token"] = token_urlsafe(32)
        context = dict.fromkeys(("products", "prompt_text", "recommendation", "error", "notice"))
        context.update(details)
        return render_template(
            "index.html",
            user_id=session.get("user_id"),
            csrf_token=session["csrf_token"],
            **context,
        ), status

    def respond_error(message, status):
        if request.path.startswith("/api/"):
            return jsonify(error=message), status
        return page(status, error=message)

    @app.before_request
    def validate_form():
        if request.method != "POST" or request.endpoint not in {
            "login", "logout", "history", "api_history"
        }:
            return None
        if request.endpoint in {"history", "api_history"} and "user_id" not in session:
            return respond_error("Сначала выберите клиента по user_id.", 403)
        expected = session.get("csrf_token")
        submitted = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
        if not expected or not submitted.isascii() or not compare_digest(expected, submitted):
            return respond_error("Обновите страницу и повторите действие.", 400)
        return None

    @app.after_request
    def set_response_headers(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        if error.code == 413:
            return respond_error("Запрос слишком большой.", 413)
        if request.path.startswith("/api/"):
            return jsonify(error="Запрос не удалось обработать."), error.code
        return error

    @app.errorhandler(ServiceError)
    def handle_service_error(error):
        return respond_error(error.message, error.status_code)

    @app.route("/")
    def index():
        return page()

    @app.route("/healthz")
    def health():
        return jsonify(status="ok")

    @app.route("/login", methods=["POST"])
    def login():
        value = request.form.get("user_id", "").strip()
        if not re.fullmatch(r"[0-9]{1,10}", value) or not 1 <= int(value) <= 2_147_483_647:
            return page(400, error="Введите целое число от 1 до 2 147 483 647.")
        user_id = int(value)
        if not check_user_id(user_id):
            return page(404, error="Клиент с таким user_id не найден.")
        session.clear()
        session["user_id"] = user_id
        session.permanent = True
        return page()

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return page()

    def analyze_history():
        user_id = session["user_id"]
        rows = rules.get_user_history(user_id)
        result = {
            "products": rows,
            "prompt_text": None,
            "recommendation": None,
        }
        if not rows:
            result["notice"] = "В истории этого клиента нет товаров."
            return result
        products_text = rules.build_products_text(rows)
        try:
            result["prompt_text"], result["recommendation"] = rules.ask_gigachat(
                user_id, products_text
            )
        except ServiceError as error:
            result["error"] = error.message
        return result

    @app.route("/history", methods=["POST"])
    def history():
        return page(**analyze_history())

    @app.route("/api/history", methods=["POST"])
    def api_history():
        return jsonify(user_id=session["user_id"], **analyze_history())

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(getenv("PORT", "8000")))
