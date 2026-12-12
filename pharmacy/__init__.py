"""Pharmacy management system — Flask application factory."""
import os
import secrets

from flask import Flask, abort, g, jsonify, request, session

from . import db
from .i18n import translate


def _load_secret_key(instance_path):
    env_key = os.environ.get("PHARMACY_SECRET_KEY")
    if env_key:
        return env_key
    path = os.path.join(instance_path, "secret_key")
    if os.path.exists(path):
        with open(path) as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(path, "w") as f:
        f.write(key)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    app.config.update(
        DATABASE=os.path.join(app.instance_path, "pharmacy.db"),
        CSRF_ENABLED=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _load_secret_key(app.instance_path)

    db.init_app(app)

    # ---- CSRF protection for every form and JSON post ----
    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return session["csrf"]

    @app.before_request
    def check_csrf():
        if request.method != "POST" or not app.config["CSRF_ENABLED"]:
            return None
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRFToken")
        if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
            if request.is_json:
                return jsonify(error=translate("csrf_error")), 400
            abort(400, description=translate("csrf_error"))
        return None

    # ---- template helpers ----
    @app.template_filter("money")
    def money(value):
        try:
            return f"{float(value or 0):,.2f}"
        except (TypeError, ValueError):
            return "0.00"

    @app.context_processor
    def inject_helpers():
        user = g.get("user")
        return {
            "t": translate,
            "lang": session.get("lang", "am"),
            "csrf_token": csrf_token,
            "settings": db.all_settings(),
            "has_role": lambda *roles: bool(user) and user["role"] in roles,
            "today": db.today(),
            "g_branches": lambda: db.query("SELECT id, name FROM branches WHERE active = 1 ORDER BY name"),
        }

    from . import admin, auth, inventory, people, purchases, reports, sales

    app.register_blueprint(auth.bp)
    app.register_blueprint(inventory.bp)
    app.register_blueprint(sales.bp)
    app.register_blueprint(people.bp)
    app.register_blueprint(purchases.bp)
    app.register_blueprint(reports.bp)
    app.register_blueprint(admin.bp)

    app.add_url_rule("/", endpoint="index", view_func=reports.dashboard)

    @app.route("/sw.js")
    def service_worker():
        # Must be served from the site root so it can control the whole app.
        response = app.send_static_file("sw.js")
        response.headers["Cache-Control"] = "no-cache"
        return response
    return app
