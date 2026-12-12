"""Login, first-run setup, roles and language switching."""
import functools
from urllib.parse import urlparse

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .db import audit, get_db, now, query
from .i18n import translate as t

bp = Blueprint("auth", __name__)

ROLES = ("admin", "pharmacist", "cashier")
MIN_PASSWORD = 6
PUBLIC_ENDPOINTS = {"auth.login", "auth.setup", "auth.set_language", "static", "service_worker"}


def login_required(*roles):
    """Require a logged-in user; optionally restrict to the given roles."""

    def decorator(view):
        @functools.wraps(view)
        def wrapped(**kwargs):
            if g.user is None:
                return redirect(url_for("auth.login", next=request.full_path))
            if roles and g.user["role"] not in roles:
                abort(403)
            return view(**kwargs)

        return wrapped

    return decorator


def _safe_next(target):
    if not target:
        return url_for("index")
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc or not target.startswith("/"):
        return url_for("index")
    return target


@bp.before_app_request
def load_user():
    g.user = None
    g.branch = None
    user_id = session.get("user_id")
    if user_id:
        g.user = query("SELECT * FROM users WHERE id = ? AND active = 1", (user_id,), one=True)
        if g.user is None:
            session.pop("user_id", None)

    if request.endpoint not in PUBLIC_ENDPOINTS and not query("SELECT id FROM users LIMIT 1"):
        return redirect(url_for("auth.setup"))

    if g.user:
        branch_id = g.user["branch_id"]
        if g.user["role"] == "admin" and session.get("branch_id"):
            branch_id = session["branch_id"]
        branch = None
        if branch_id:
            branch = query("SELECT * FROM branches WHERE id = ?", (branch_id,), one=True)
        if branch is None:
            branch = query("SELECT * FROM branches WHERE active = 1 ORDER BY id LIMIT 1", one=True)
        g.branch = branch
    return None


@bp.route("/setup", methods=("GET", "POST"))
def setup():
    """First run: create the owner account and name the pharmacy."""
    if query("SELECT id FROM users LIMIT 1"):
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        name = request.form.get("pharmacy_name", "").strip()
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        error = None
        if not (name and full_name and username):
            error = t("fill_required")
        elif len(password) < MIN_PASSWORD:
            error = t("password_too_short")
        elif password != request.form.get("confirm", ""):
            error = t("password_mismatch")
        if error:
            flash(error, "error")
        else:
            db = get_db()
            db.execute("UPDATE settings SET value = ? WHERE key = 'pharmacy_name'", (name,))
            branch = query("SELECT id FROM branches ORDER BY id LIMIT 1", one=True)
            cur = db.execute(
                "INSERT INTO users (username, password_hash, full_name, role, branch_id, created_at)"
                " VALUES (?, ?, ?, 'admin', ?, ?)",
                (username, generate_password_hash(password), full_name, branch["id"], now()),
            )
            db.commit()
            audit("setup", f"owner account {username} created", user_id=cur.lastrowid)
            session.clear()
            session["user_id"] = cur.lastrowid
            flash(t("setup_done"), "success")
            return redirect(url_for("index"))
    return render_template("auth/setup.html")


@bp.route("/login", methods=("GET", "POST"))
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        user = query("SELECT * FROM users WHERE username = ?", (username,), one=True)
        if user is None or not check_password_hash(user["password_hash"], password):
            audit("login_failed", username, user_id=None)
            flash(t("bad_login"), "error")
        elif not user["active"]:
            flash(t("account_disabled"), "error")
        else:
            lang = session.get("lang")
            session.clear()
            if lang:
                session["lang"] = lang
            session["user_id"] = user["id"]
            audit("login", username, user_id=user["id"])
            return redirect(_safe_next(request.args.get("next")))
    return render_template("auth/login.html")


@bp.route("/logout", methods=("POST",))
def logout():
    if g.user:
        audit("logout", g.user["username"])
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang
    return redirect(url_for("auth.login"))


@bp.route("/password", methods=("GET", "POST"))
@login_required()
def change_password():
    if request.method == "POST":
        current = request.form.get("current", "")
        new = request.form.get("password", "")
        if not check_password_hash(g.user["password_hash"], current):
            flash(t("wrong_current_password"), "error")
        elif len(new) < MIN_PASSWORD:
            flash(t("password_too_short"), "error")
        elif new != request.form.get("confirm", ""):
            flash(t("password_mismatch"), "error")
        else:
            get_db().execute(
                "UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), g.user["id"])
            )
            get_db().commit()
            audit("password_changed", g.user["username"])
            flash(t("saved"), "success")
            return redirect(url_for("index"))
    return render_template("auth/password.html")


@bp.route("/lang/<code>")
def set_language(code):
    if code in ("am", "en"):
        session["lang"] = code
    return redirect(_safe_next(request.referrer and urlparse(request.referrer).path))
