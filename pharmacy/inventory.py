"""Medicines, batches (stock), adjustments, transfers and alerts."""
import sqlite3
from datetime import date, timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import login_required
from .db import audit, get_db, get_setting, now, query, today
from .i18n import translate as t
from .utils import parse_date, parse_float, parse_int, safe_next

bp = Blueprint("inventory", __name__)

FORMS = ("tablet", "capsule", "syrup", "suspension", "injection", "cream", "ointment", "drops", "inhaler", "suppository", "powder", "other")

STOCK_SQL = """
SELECT m.*,
       COALESCE(SUM(CASE WHEN b.expiry_date >= :today THEN b.quantity END), 0) AS stock,
       COALESCE(SUM(CASE WHEN b.expiry_date <  :today THEN b.quantity END), 0) AS expired_qty,
       MIN(CASE WHEN b.quantity > 0 AND b.expiry_date >= :today THEN b.expiry_date END) AS next_expiry
FROM medicines m
LEFT JOIN batches b ON b.medicine_id = m.id AND b.branch_id = :branch
WHERE m.active = 1 {where}
GROUP BY m.id
{having}
ORDER BY m.name COLLATE NOCASE
"""


def warning_days():
    return parse_int(get_setting("expiry_warning_days"), 90) or 90


def medicines_with_stock(branch_id, search="", having=""):
    where = ""
    params = {"today": today(), "branch": branch_id}
    if search:
        where = "AND (m.name LIKE :q OR m.generic_name LIKE :q OR m.barcode = :exact)"
        params["q"] = f"%{search}%"
        params["exact"] = search
    return query(STOCK_SQL.format(where=where, having=having), params)


def low_stock(branch_id):
    return medicines_with_stock(branch_id, having="HAVING stock <= m.reorder_level")


def expiring_batches(branch_id, days=None):
    limit = (date.today() + timedelta(days=days or warning_days())).isoformat()
    return query(
        "SELECT b.*, m.name, m.generic_name, m.strength FROM batches b JOIN medicines m ON m.id = b.medicine_id"
        " WHERE b.branch_id = ? AND b.quantity > 0 AND b.expiry_date >= ? AND b.expiry_date <= ?"
        " ORDER BY b.expiry_date",
        (branch_id, today(), limit),
    )


def expired_batches(branch_id):
    return query(
        "SELECT b.*, m.name, m.generic_name, m.strength FROM batches b JOIN medicines m ON m.id = b.medicine_id"
        " WHERE b.branch_id = ? AND b.quantity > 0 AND b.expiry_date < ? ORDER BY b.expiry_date",
        (branch_id, today()),
    )


def _medicine_form():
    f = request.form
    data = {
        "name": f.get("name", "").strip(),
        "generic_name": f.get("generic_name", "").strip(),
        "form": f.get("form", "").strip(),
        "strength": f.get("strength", "").strip(),
        "manufacturer": f.get("manufacturer", "").strip(),
        "barcode": f.get("barcode", "").strip() or None,
        "unit_price": parse_float(f.get("unit_price")),
        "requires_prescription": 1 if f.get("requires_prescription") else 0,
        "reorder_level": parse_int(f.get("reorder_level"), 10),
    }
    errors = []
    if not data["name"] or not data["generic_name"]:
        errors.append(t("fill_required"))
    if data["unit_price"] is None or data["unit_price"] < 0:
        errors.append(t("invalid_price"))
    if data["reorder_level"] is None or data["reorder_level"] < 0:
        errors.append(t("invalid_number"))
    return data, errors


@bp.route("/medicines")
@login_required()
def medicines():
    q = request.args.get("q", "").strip()
    show = request.args.get("show", "")
    having = "HAVING stock <= m.reorder_level" if show == "low" else ""
    rows = medicines_with_stock(g.branch["id"], q, having)
    return render_template("inventory/medicines.html", rows=rows, q=q, show=show, warn_until=(date.today() + timedelta(days=warning_days())).isoformat())


@bp.route("/medicines/new", methods=("GET", "POST"))
@login_required("admin", "pharmacist")
def medicine_new():
    data = {}
    if request.method == "POST":
        data, errors = _medicine_form()
        if not errors:
            try:
                db = get_db()
                cur = db.execute(
                    "INSERT INTO medicines (name, generic_name, form, strength, manufacturer, barcode, unit_price,"
                    " requires_prescription, reorder_level, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (data["name"], data["generic_name"], data["form"], data["strength"], data["manufacturer"],
                     data["barcode"], data["unit_price"], data["requires_prescription"], data["reorder_level"], now()),
                )
                db.commit()
                audit("medicine_created", f"#{cur.lastrowid} {data['name']}")
                flash(t("saved"), "success")
                return redirect(url_for("inventory.medicine_detail", med_id=cur.lastrowid))
            except sqlite3.IntegrityError:
                errors.append(t("barcode_taken"))
        for e in errors:
            flash(e, "error")
    return render_template("inventory/medicine_form.html", med=data, forms=FORMS)


def _get_medicine(med_id):
    med = query("SELECT * FROM medicines WHERE id = ?", (med_id,), one=True)
    if med is None:
        abort(404)
    return med


@bp.route("/medicines/<int:med_id>/edit", methods=("GET", "POST"))
@login_required("admin", "pharmacist")
def medicine_edit(med_id):
    med = dict(_get_medicine(med_id))
    if request.method == "POST":
        data, errors = _medicine_form()
        if not errors:
            try:
                db = get_db()
                db.execute(
                    "UPDATE medicines SET name=?, generic_name=?, form=?, strength=?, manufacturer=?, barcode=?,"
                    " unit_price=?, requires_prescription=?, reorder_level=? WHERE id=?",
                    (data["name"], data["generic_name"], data["form"], data["strength"], data["manufacturer"],
                     data["barcode"], data["unit_price"], data["requires_prescription"], data["reorder_level"], med_id),
                )
                db.commit()
                changes = ", ".join(f"{k}: {med[k]} → {v}" for k, v in data.items() if med.get(k) != v)
                audit("medicine_updated", f"#{med_id} {changes}")
                flash(t("saved"), "success")
                return redirect(url_for("inventory.medicine_detail", med_id=med_id))
            except sqlite3.IntegrityError:
                errors.append(t("barcode_taken"))
        for e in errors:
            flash(e, "error")
        med.update(data)
    return render_template("inventory/medicine_form.html", med=med, forms=FORMS)


@bp.route("/medicines/<int:med_id>")
@login_required()
def medicine_detail(med_id):
    med = _get_medicine(med_id)
    batches = query(
        "SELECT * FROM batches WHERE medicine_id = ? AND branch_id = ? AND quantity > 0 ORDER BY expiry_date",
        (med_id, g.branch["id"]),
    )
    adjustments = query(
        "SELECT a.*, b.batch_no, u.full_name FROM stock_adjustments a JOIN batches b ON b.id = a.batch_id"
        " LEFT JOIN users u ON u.id = a.user_id WHERE b.medicine_id = ? AND b.branch_id = ?"
        " ORDER BY a.id DESC LIMIT 30",
        (med_id, g.branch["id"]),
    )
    branches = query("SELECT * FROM branches WHERE active = 1 AND id != ? ORDER BY name", (g.branch["id"],))
    stock = sum(b["quantity"] for b in batches if b["expiry_date"] >= today())
    return render_template("inventory/medicine_detail.html", med=med, batches=batches, adjustments=adjustments,
                           branches=branches, stock=stock)


@bp.route("/medicines/<int:med_id>/deactivate", methods=("POST",))
@login_required("admin")
def medicine_deactivate(med_id):
    med = _get_medicine(med_id)
    get_db().execute("UPDATE medicines SET active = 0 WHERE id = ?", (med_id,))
    get_db().commit()
    audit("medicine_deactivated", f"#{med_id} {med['name']}")
    flash(t("saved"), "success")
    return redirect(url_for("inventory.medicines"))


@bp.route("/medicines/<int:med_id>/stock", methods=("POST",))
@login_required("admin", "pharmacist")
def add_stock(med_id):
    """Add opening / manual stock as a new batch (purchases add stock automatically)."""
    med = _get_medicine(med_id)
    qty = parse_int(request.form.get("quantity"))
    expiry = parse_date(request.form.get("expiry_date"))
    cost = parse_float(request.form.get("cost_price"), 0)
    batch_no = request.form.get("batch_no", "").strip()
    if not qty or qty <= 0 or not expiry or cost is None or cost < 0:
        flash(t("invalid_stock_entry"), "error")
        return redirect(url_for("inventory.medicine_detail", med_id=med_id))
    db = get_db()
    cur = db.execute(
        "INSERT INTO batches (medicine_id, branch_id, batch_no, expiry_date, quantity, cost_price, created_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (med_id, g.branch["id"], batch_no, expiry, qty, cost, now()),
    )
    db.execute(
        "INSERT INTO stock_adjustments (batch_id, quantity_change, reason, notes, user_id, created_at)"
        " VALUES (?, ?, 'opening', ?, ?, ?)",
        (cur.lastrowid, qty, request.form.get("notes", ""), g.user["id"], now()),
    )
    db.commit()
    audit("stock_added", f"{med['name']} batch {batch_no} +{qty} exp {expiry}")
    flash(t("saved"), "success")
    return redirect(url_for("inventory.medicine_detail", med_id=med_id))


def _get_batch(batch_id):
    batch = query(
        "SELECT b.*, m.name FROM batches b JOIN medicines m ON m.id = b.medicine_id WHERE b.id = ? AND b.branch_id = ?",
        (batch_id, g.branch["id"]), one=True,
    )
    if batch is None:
        abort(404)
    return batch


@bp.route("/batches/<int:batch_id>/adjust", methods=("POST",))
@login_required("admin", "pharmacist")
def adjust_batch(batch_id):
    """Write off damaged/expired units, or correct a count."""
    batch = _get_batch(batch_id)
    reason = request.form.get("reason")
    qty = parse_int(request.form.get("quantity"))
    notes = request.form.get("notes", "").strip()
    if reason not in ("damaged", "expired", "correction") or qty is None or qty == 0:
        flash(t("invalid_number"), "error")
        return redirect(url_for("inventory.medicine_detail", med_id=batch["medicine_id"]))
    change = -abs(qty) if reason in ("damaged", "expired") else qty
    if batch["quantity"] + change < 0:
        flash(t("not_enough_stock"), "error")
        return redirect(url_for("inventory.medicine_detail", med_id=batch["medicine_id"]))
    db = get_db()
    db.execute("UPDATE batches SET quantity = quantity + ? WHERE id = ?", (change, batch_id))
    db.execute(
        "INSERT INTO stock_adjustments (batch_id, quantity_change, reason, notes, user_id, created_at) VALUES (?,?,?,?,?,?)",
        (batch_id, change, reason, notes, g.user["id"], now()),
    )
    db.commit()
    audit("stock_adjusted", f"{batch['name']} batch {batch['batch_no']} {change:+d} ({reason}) {notes}")
    flash(t("saved"), "success")
    if request.form.get("back"):
        return redirect(safe_next(request.form.get("back")))
    return redirect(url_for("inventory.medicine_detail", med_id=batch["medicine_id"]))


@bp.route("/batches/<int:batch_id>/transfer", methods=("POST",))
@login_required("admin")
def transfer_batch(batch_id):
    """Move units of a batch to another branch."""
    batch = _get_batch(batch_id)
    qty = parse_int(request.form.get("quantity"))
    to_branch = query("SELECT * FROM branches WHERE id = ? AND active = 1",
                      (parse_int(request.form.get("branch_id")),), one=True)
    if not to_branch or to_branch["id"] == batch["branch_id"] or not qty or qty <= 0 or qty > batch["quantity"]:
        flash(t("invalid_transfer"), "error")
        return redirect(url_for("inventory.medicine_detail", med_id=batch["medicine_id"]))
    db = get_db()
    db.execute("UPDATE batches SET quantity = quantity - ? WHERE id = ?", (qty, batch_id))
    cur = db.execute(
        "INSERT INTO batches (medicine_id, branch_id, batch_no, expiry_date, quantity, cost_price, created_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (batch["medicine_id"], to_branch["id"], batch["batch_no"], batch["expiry_date"], qty, batch["cost_price"], now()),
    )
    note = f"{g.branch['name']} → {to_branch['name']}"
    db.execute(
        "INSERT INTO stock_adjustments (batch_id, quantity_change, reason, notes, user_id, created_at) VALUES (?,?,?,?,?,?)",
        (batch_id, -qty, "transfer_out", note, g.user["id"], now()),
    )
    db.execute(
        "INSERT INTO stock_adjustments (batch_id, quantity_change, reason, notes, user_id, created_at) VALUES (?,?,?,?,?,?)",
        (cur.lastrowid, qty, "transfer_in", note, g.user["id"], now()),
    )
    db.commit()
    audit("stock_transferred", f"{batch['name']} batch {batch['batch_no']} x{qty} {note}")
    flash(t("saved"), "success")
    return redirect(url_for("inventory.medicine_detail", med_id=batch["medicine_id"]))


@bp.route("/alerts")
@login_required()
def alerts():
    branch_id = g.branch["id"]
    return render_template(
        "inventory/alerts.html",
        low=low_stock(branch_id),
        expiring=expiring_batches(branch_id),
        expired=expired_batches(branch_id),
        days=warning_days(),
    )
