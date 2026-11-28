"""Owner/administrator tools: users, branches, settings, audit log, backup, interactions."""
import os
import sqlite3
import tempfile
from datetime import datetime

from flask import Blueprint, abort, after_this_request, flash, g, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import generate_password_hash

from .auth import MIN_PASSWORD, ROLES, login_required
from .db import DEFAULT_SETTINGS, audit, backup_to, get_db, now, query
from .i18n import translate as t
from .utils import parse_int

bp = Blueprint("admin", __name__, url_prefix="/admin")


# ---------------------------------------------------------------- users

@bp.route("/users")
@login_required("admin")
def users():
    rows = query("SELECT u.*, b.name AS branch FROM users u LEFT JOIN branches b ON b.id = u.branch_id ORDER BY u.full_name")
    return render_template("admin/users.html", rows=rows)


@bp.route("/users/new", methods=("GET", "POST"))
@bp.route("/users/<int:user_id>/edit", methods=("GET", "POST"))
@login_required("admin")
def user_form(user_id=None):
    u = {}
    if user_id:
        row = query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)
        if row is None:
            abort(404)
        u = dict(row)
    branches = query("SELECT * FROM branches WHERE active = 1 ORDER BY name")
    if request.method == "POST":
        f = request.form
        data = {
            "username": f.get("username", "").strip().lower(),
            "full_name": f.get("full_name", "").strip(),
            "role": f.get("role"),
            "branch_id": parse_int(f.get("branch_id")),
            "active": 1 if f.get("active") else 0,
        }
        password = f.get("password", "")
        error = None
        if not data["username"] or not data["full_name"] or data["role"] not in ROLES:
            error = t("fill_required")
        elif (not user_id or password) and len(password) < MIN_PASSWORD:
            error = t("password_too_short")
        elif user_id == g.user["id"] and (data["role"] != "admin" or not data["active"]):
            error = t("cannot_demote_self")
        elif query("SELECT id FROM users WHERE username = ? AND id != ?", (data["username"], user_id or 0), one=True):
            error = t("username_taken")
        if error:
            flash(error, "error")
            u.update(data)
        else:
            db = get_db()
            if user_id:
                db.execute("UPDATE users SET username=?, full_name=?, role=?, branch_id=?, active=? WHERE id=?",
                           (data["username"], data["full_name"], data["role"], data["branch_id"], data["active"], user_id))
                if password:
                    db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(password), user_id))
                audit("user_updated", f"{data['username']} role={data['role']} active={data['active']}"
                      + (" password reset" if password else ""), commit=False)
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, full_name, role, branch_id, active, created_at)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (data["username"], generate_password_hash(password), data["full_name"], data["role"],
                     data["branch_id"], data["active"], now()),
                )
                audit("user_created", f"{data['username']} role={data['role']}", commit=False)
            db.commit()
            flash(t("saved"), "success")
            return redirect(url_for("admin.users"))
    return render_template("admin/user_form.html", u=u, branches=branches, roles=ROLES)


# ---------------------------------------------------------------- branches

@bp.route("/branches", methods=("GET", "POST"))
@login_required("admin")
def branches():
    if request.method == "POST":
        branch_id = parse_int(request.form.get("id"))
        name = request.form.get("name", "").strip()
        address = request.form.get("address", "").strip()
        phone = request.form.get("phone", "").strip()
        active = 1 if request.form.get("active") else 0
        if not name:
            flash(t("fill_required"), "error")
        else:
            db = get_db()
            try:
                if branch_id:
                    if not active and branch_id == g.branch["id"]:
                        flash(t("cannot_disable_current_branch"), "error")
                        return redirect(url_for("admin.branches"))
                    db.execute("UPDATE branches SET name=?, address=?, phone=?, active=? WHERE id=?",
                               (name, address, phone, active, branch_id))
                    audit("branch_updated", f"#{branch_id} {name} active={active}", commit=False)
                else:
                    db.execute("INSERT INTO branches (name, address, phone) VALUES (?,?,?)", (name, address, phone))
                    audit("branch_created", name, commit=False)
                db.commit()
                flash(t("saved"), "success")
            except sqlite3.IntegrityError:
                db.rollback()
                flash(t("name_taken"), "error")
        return redirect(url_for("admin.branches"))
    rows = query(
        "SELECT b.*, (SELECT COUNT(*) FROM users u WHERE u.branch_id = b.id) AS staff,"
        " (SELECT COALESCE(SUM(quantity * cost_price), 0) FROM batches WHERE branch_id = b.id) AS stock_value"
        " FROM branches b ORDER BY b.name")
    return render_template("admin/branches.html", rows=rows)


@bp.route("/switch-branch", methods=("POST",))
@login_required("admin")
def switch_branch():
    branch = query("SELECT * FROM branches WHERE id = ? AND active = 1", (parse_int(request.form.get("branch_id")),), one=True)
    if branch:
        session["branch_id"] = branch["id"]
        flash(t("branch_switched").format(name=branch["name"]), "success")
    return redirect(url_for("index"))


# ---------------------------------------------------------------- settings

@bp.route("/settings", methods=("GET", "POST"))
@login_required("admin")
def settings_page():
    if request.method == "POST":
        db = get_db()
        days = parse_int(request.form.get("expiry_warning_days"))
        if days is None or days < 1 or days > 730:
            flash(t("invalid_number"), "error")
            return redirect(url_for("admin.settings_page"))
        for key in DEFAULT_SETTINGS:
            value = request.form.get(key, "").strip()
            db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                       (key, value))
        audit("settings_updated", "", commit=False)
        db.commit()
        flash(t("saved"), "success")
        return redirect(url_for("admin.settings_page"))
    return render_template("admin/settings.html")


# ---------------------------------------------------------------- audit log

@bp.route("/audit")
@login_required("admin")
def audit_log():
    q = request.args.get("q", "").strip()
    page = max(parse_int(request.args.get("page"), 1) or 1, 1)
    rows = query(
        "SELECT a.*, u.full_name, u.username FROM audit_log a LEFT JOIN users u ON u.id = a.user_id"
        " WHERE a.action LIKE ? OR a.details LIKE ? OR u.username LIKE ? ORDER BY a.id DESC LIMIT 100 OFFSET ?",
        (f"%{q}%", f"%{q}%", f"%{q}%", (page - 1) * 100),
    )
    return render_template("admin/audit.html", rows=rows, q=q, page=page)


# ---------------------------------------------------------------- backup

@bp.route("/backup")
@login_required("admin")
def backup_page():
    return render_template("admin/backup.html")


@bp.route("/backup/download", methods=("POST",))
@login_required("admin")
def backup_download():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    backup_to(path)
    audit("backup_downloaded", "")

    @after_this_request
    def cleanup(response):
        response.call_on_close(lambda: os.path.exists(path) and os.remove(path))
        return response

    return send_file(path, as_attachment=True, download_name=f"pharmacy-backup-{datetime.now():%Y%m%d-%H%M}.db")


# ---------------------------------------------------------------- interactions

@bp.route("/interactions", methods=("GET", "POST"))
@login_required("admin", "pharmacist")
def interactions():
    if request.method == "POST":
        a = request.form.get("generic_a", "").strip().lower()
        b = request.form.get("generic_b", "").strip().lower()
        severity = request.form.get("severity")
        description = request.form.get("description", "").strip()
        if not a or not b or a == b or severity not in ("minor", "moderate", "major") or not description:
            flash(t("fill_required"), "error")
        else:
            a, b = sorted((a, b))
            db = get_db()
            db.execute(
                "INSERT INTO interactions (generic_a, generic_b, severity, description) VALUES (?,?,?,?)"
                " ON CONFLICT(generic_a, generic_b) DO UPDATE SET severity = excluded.severity, description = excluded.description",
                (a, b, severity, description),
            )
            audit("interaction_saved", f"{a} + {b} ({severity})", commit=False)
            db.commit()
            flash(t("saved"), "success")
        return redirect(url_for("admin.interactions"))
    rows = query("SELECT * FROM interactions ORDER BY generic_a, generic_b")
    return render_template("admin/interactions.html", rows=rows)


@bp.route("/interactions/<int:rule_id>/delete", methods=("POST",))
@login_required("admin")
def interaction_delete(rule_id):
    rule = query("SELECT * FROM interactions WHERE id = ?", (rule_id,), one=True)
    if rule:
        get_db().execute("DELETE FROM interactions WHERE id = ?", (rule_id,))
        audit("interaction_deleted", f"{rule['generic_a']} + {rule['generic_b']}")
        flash(t("deleted"), "success")
    return redirect(url_for("admin.interactions"))
