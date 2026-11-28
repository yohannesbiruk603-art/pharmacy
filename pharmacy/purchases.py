"""Suppliers, purchase orders, receiving stock and supplier debt."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import login_required
from .db import audit, get_db, now, query, today
from .i18n import translate as t
from .utils import parse_date, parse_float, parse_int

bp = Blueprint("purchases", __name__)

SUPPLIER_FIELDS = ("name", "phone", "email", "address", "tin")

BALANCE_SQL = """
SELECT s.*,
  COALESCE((SELECT SUM(total) FROM purchases p WHERE p.supplier_id = s.id AND p.status = 'received'), 0) AS purchased,
  COALESCE((SELECT SUM(amount) FROM supplier_payments sp WHERE sp.supplier_id = s.id), 0) AS paid
FROM suppliers s
"""


def _get_supplier(supplier_id):
    row = query(BALANCE_SQL + " WHERE s.id = ?", (supplier_id,), one=True)
    if row is None:
        abort(404)
    return row


@bp.route("/suppliers")
@login_required("admin", "pharmacist")
def suppliers():
    rows = query(BALANCE_SQL + " ORDER BY s.name COLLATE NOCASE")
    return render_template("purchases/suppliers.html", rows=rows)


@bp.route("/suppliers/new", methods=("GET", "POST"))
@bp.route("/suppliers/<int:supplier_id>/edit", methods=("GET", "POST"))
@login_required("admin", "pharmacist")
def supplier_form(supplier_id=None):
    s = dict(_get_supplier(supplier_id)) if supplier_id else {}
    if request.method == "POST":
        data = {f: request.form.get(f, "").strip() for f in SUPPLIER_FIELDS}
        if not data["name"]:
            flash(t("fill_required"), "error")
            s.update(data)
        else:
            db = get_db()
            if supplier_id:
                db.execute(f"UPDATE suppliers SET {', '.join(f + ' = ?' for f in SUPPLIER_FIELDS)} WHERE id = ?",
                           [data[f] for f in SUPPLIER_FIELDS] + [supplier_id])
                audit("supplier_updated", f"#{supplier_id} {data['name']}", commit=False)
            else:
                cur = db.execute(f"INSERT INTO suppliers ({', '.join(SUPPLIER_FIELDS)}, created_at) VALUES (?,?,?,?,?,?)",
                                 [data[f] for f in SUPPLIER_FIELDS] + [now()])
                supplier_id = cur.lastrowid
                audit("supplier_created", f"#{supplier_id} {data['name']}", commit=False)
            db.commit()
            flash(t("saved"), "success")
            return redirect(url_for("purchases.supplier_detail", supplier_id=supplier_id))
    return render_template("purchases/supplier_form.html", s=s)


@bp.route("/suppliers/<int:supplier_id>")
@login_required("admin", "pharmacist")
def supplier_detail(supplier_id):
    s = _get_supplier(supplier_id)
    orders = query("SELECT * FROM purchases WHERE supplier_id = ? ORDER BY id DESC", (supplier_id,))
    payments = query(
        "SELECT sp.*, u.full_name FROM supplier_payments sp LEFT JOIN users u ON u.id = sp.user_id"
        " WHERE sp.supplier_id = ? ORDER BY sp.id DESC", (supplier_id,))
    return render_template("purchases/supplier_detail.html", s=s, orders=orders, payments=payments)


@bp.route("/suppliers/<int:supplier_id>/pay", methods=("POST",))
@login_required("admin")
def supplier_pay(supplier_id):
    s = _get_supplier(supplier_id)
    amount = parse_float(request.form.get("amount"))
    purchase_id = parse_int(request.form.get("purchase_id"))
    if purchase_id and not query("SELECT id FROM purchases WHERE id = ? AND supplier_id = ?", (purchase_id, supplier_id), one=True):
        purchase_id = None
    if not amount or amount <= 0:
        flash(t("invalid_price"), "error")
    else:
        db = get_db()
        db.execute(
            "INSERT INTO supplier_payments (supplier_id, purchase_id, amount, method, reference, user_id, created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (supplier_id, purchase_id, amount, request.form.get("method", ""), request.form.get("reference", "").strip(),
             g.user["id"], now()),
        )
        audit("supplier_paid", f"{s['name']} {amount:.2f}", commit=False)
        db.commit()
        flash(t("saved"), "success")
    return redirect(url_for("purchases.supplier_detail", supplier_id=supplier_id))


# ---------------------------------------------------------------- purchases

@bp.route("/purchases")
@login_required("admin", "pharmacist")
def purchase_list():
    rows = query(
        "SELECT p.*, s.name AS supplier, b.name AS branch FROM purchases p JOIN suppliers s ON s.id = p.supplier_id"
        " JOIN branches b ON b.id = p.branch_id WHERE p.branch_id = ? ORDER BY p.id DESC LIMIT 300",
        (g.branch["id"],),
    )
    return render_template("purchases/list.html", rows=rows)


@bp.route("/purchases/new", methods=("GET", "POST"))
@login_required("admin", "pharmacist")
def purchase_new():
    suppliers = query("SELECT id, name FROM suppliers ORDER BY name COLLATE NOCASE")
    medicines = query("SELECT id, name, strength, form FROM medicines WHERE active = 1 ORDER BY name COLLATE NOCASE")
    if request.method == "POST":
        f = request.form
        supplier_id = parse_int(f.get("supplier_id"))
        lines, errors = [], []
        rows = zip(f.getlist("medicine_id"), f.getlist("batch_no"), f.getlist("expiry_date"),
                   f.getlist("quantity"), f.getlist("cost_price"))
        valid_meds = {m["id"] for m in medicines}
        for med_id, batch_no, expiry, qty, cost in rows:
            if not med_id and not qty:
                continue
            med_id, qty, cost, expiry = parse_int(med_id), parse_int(qty), parse_float(cost), parse_date(expiry)
            if med_id not in valid_meds or not qty or qty <= 0 or cost is None or cost < 0 or not expiry:
                errors.append(t("invalid_purchase_line"))
                break
            if expiry <= today():
                errors.append(t("expiry_in_past"))
                break
            lines.append((med_id, batch_no.strip(), expiry, qty, cost))
        if not query("SELECT id FROM suppliers WHERE id = ?", (supplier_id,), one=True):
            errors.append(t("choose_supplier"))
        if not lines and not errors:
            errors.append(t("cart_empty"))
        if errors:
            for e in errors:
                flash(e, "error")
        else:
            total = round(sum(q * c for _, _, _, q, c in lines), 2)
            db = get_db()
            cur = db.execute(
                "INSERT INTO purchases (supplier_id, branch_id, invoice_no, total, notes, user_id, created_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (supplier_id, g.branch["id"], f.get("invoice_no", "").strip(), total, f.get("notes", "").strip(),
                 g.user["id"], now()),
            )
            pid = cur.lastrowid
            db.executemany(
                "INSERT INTO purchase_items (purchase_id, medicine_id, batch_no, expiry_date, quantity, cost_price)"
                " VALUES (?,?,?,?,?,?)",
                [(pid, *line) for line in lines],
            )
            audit("purchase_created", f"#{pid} total {total:.2f}", commit=False)
            db.commit()
            if f.get("receive_now"):
                _receive(pid)
            flash(t("saved"), "success")
            return redirect(url_for("purchases.purchase_detail", purchase_id=pid))
    return render_template("purchases/form.html", suppliers=suppliers, medicines=medicines)


def _get_purchase(purchase_id):
    p = query(
        "SELECT p.*, s.name AS supplier, b.name AS branch, u.full_name AS created_by FROM purchases p"
        " JOIN suppliers s ON s.id = p.supplier_id JOIN branches b ON b.id = p.branch_id"
        " LEFT JOIN users u ON u.id = p.user_id WHERE p.id = ?",
        (purchase_id,), one=True,
    )
    if p is None:
        abort(404)
    return p


def _receive(purchase_id):
    p = _get_purchase(purchase_id)
    if p["status"] != "ordered":
        return False
    db = get_db()
    for item in query("SELECT * FROM purchase_items WHERE purchase_id = ?", (purchase_id,)):
        db.execute(
            "INSERT INTO batches (medicine_id, branch_id, batch_no, expiry_date, quantity, cost_price, purchase_id, created_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (item["medicine_id"], p["branch_id"], item["batch_no"], item["expiry_date"], item["quantity"],
             item["cost_price"], purchase_id, now()),
        )
    db.execute("UPDATE purchases SET status = 'received', received_at = ? WHERE id = ?", (now(), purchase_id))
    audit("purchase_received", f"#{purchase_id}", commit=False)
    db.commit()
    return True


@bp.route("/purchases/<int:purchase_id>")
@login_required("admin", "pharmacist")
def purchase_detail(purchase_id):
    p = _get_purchase(purchase_id)
    items = query(
        "SELECT pi.*, m.name, m.strength FROM purchase_items pi JOIN medicines m ON m.id = pi.medicine_id"
        " WHERE pi.purchase_id = ?", (purchase_id,))
    paid = query("SELECT COALESCE(SUM(amount),0) AS v FROM supplier_payments WHERE purchase_id = ?", (purchase_id,), one=True)["v"]
    return render_template("purchases/detail.html", p=p, items=items, paid=paid)


@bp.route("/purchases/<int:purchase_id>/receive", methods=("POST",))
@login_required("admin", "pharmacist")
def purchase_receive(purchase_id):
    if _receive(purchase_id):
        flash(t("stock_received"), "success")
    else:
        flash(t("already_processed"), "error")
    return redirect(url_for("purchases.purchase_detail", purchase_id=purchase_id))


@bp.route("/purchases/<int:purchase_id>/cancel", methods=("POST",))
@login_required("admin")
def purchase_cancel(purchase_id):
    p = _get_purchase(purchase_id)
    if p["status"] == "ordered":
        get_db().execute("UPDATE purchases SET status = 'cancelled' WHERE id = ?", (purchase_id,))
        audit("purchase_cancelled", f"#{purchase_id}")
        flash(t("saved"), "success")
    return redirect(url_for("purchases.purchase_detail", purchase_id=purchase_id))
