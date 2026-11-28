"""Point of sale, safety checks, receipts and returns."""
import re
from itertools import combinations

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from .auth import login_required
from .db import audit, get_db, now, query, today
from .i18n import translate as t
from .utils import parse_date, parse_float, parse_int

bp = Blueprint("sales", __name__)

PAYMENT_METHODS = ("cash", "telebirr", "bank")


class SaleError(Exception):
    pass


# ---------------------------------------------------------------- safety checks

def generic_parts(generic_name):
    """'Amoxicillin + Clavulanic acid' -> {'amoxicillin', 'clavulanic acid'}"""
    return {p.strip().lower() for p in re.split(r"[+/,;&]| and ", generic_name or "") if p.strip()}


def check_warnings(med_ids, customer_id=None):
    """Return drug-interaction and allergy warnings for a cart."""
    med_ids = sorted({int(i) for i in med_ids})
    if not med_ids:
        return []
    marks = ",".join("?" * len(med_ids))
    meds = query(f"SELECT id, name, generic_name FROM medicines WHERE id IN ({marks})", med_ids)
    parts = {m["id"]: generic_parts(m["generic_name"]) for m in meds}
    names = {m["id"]: m["name"] for m in meds}
    warnings = []

    all_parts = sorted(set().union(*parts.values())) if parts else []
    if len(meds) > 1 and all_parts:
        pm = ",".join("?" * len(all_parts))
        rules = query(
            f"SELECT * FROM interactions WHERE generic_a IN ({pm}) AND generic_b IN ({pm})", all_parts + all_parts
        )
        for a, b in combinations(meds, 2):
            for rule in rules:
                pa, pb = parts[a["id"]], parts[b["id"]]
                if (rule["generic_a"] in pa and rule["generic_b"] in pb) or (rule["generic_a"] in pb and rule["generic_b"] in pa):
                    warnings.append({
                        "type": "interaction",
                        "severity": rule["severity"],
                        "message": f"{names[a['id']]} + {names[b['id']]}: {rule['description']}",
                    })

    if customer_id:
        customer = query("SELECT name, allergies FROM customers WHERE id = ?", (customer_id,), one=True)
        allergies = [a.strip().lower() for a in (customer["allergies"] or "").split(",")] if customer else []
        for allergy in filter(lambda a: len(a) >= 3, allergies):
            for m in meds:
                if allergy in m["name"].lower() or any(allergy in p for p in parts[m["id"]]):
                    warnings.append({
                        "type": "allergy",
                        "severity": "major",
                        "message": t("allergy_warning").format(customer=customer["name"], allergy=allergy, medicine=m["name"]),
                    })
    return warnings


# ---------------------------------------------------------------- POS screens & APIs

@bp.route("/pos")
@login_required()
def pos():
    return render_template("sales/pos.html", methods=PAYMENT_METHODS)


@bp.route("/api/medicines")
@login_required()
def api_medicines():
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify([])
    rows = query(
        """SELECT m.id, m.name, m.generic_name, m.strength, m.form, m.unit_price, m.requires_prescription, m.barcode,
                  COALESCE(SUM(CASE WHEN b.expiry_date >= ? THEN b.quantity END), 0) AS stock
           FROM medicines m LEFT JOIN batches b ON b.medicine_id = m.id AND b.branch_id = ?
           WHERE m.active = 1 AND (m.name LIKE ? OR m.generic_name LIKE ? OR m.barcode = ?)
           GROUP BY m.id ORDER BY (m.barcode = ?) DESC, m.name COLLATE NOCASE LIMIT 20""",
        (today(), g.branch["id"], f"%{q}%", f"%{q}%", q, q),
    )
    return jsonify([dict(r) for r in rows])


@bp.route("/api/customers")
@login_required()
def api_customers():
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify([])
    rows = query(
        "SELECT id, name, phone, allergies FROM customers WHERE name LIKE ? OR phone LIKE ? ORDER BY name LIMIT 15",
        (f"%{q}%", f"%{q}%"),
    )
    return jsonify([dict(r) for r in rows])


@bp.route("/api/customers/<int:customer_id>/prescriptions")
@login_required()
def api_customer_prescriptions(customer_id):
    rows = query(
        "SELECT id, doctor_name, facility, issue_date FROM prescriptions WHERE customer_id = ? ORDER BY issue_date DESC LIMIT 10",
        (customer_id,),
    )
    return jsonify([dict(r) for r in rows])


@bp.route("/api/check", methods=("POST",))
@login_required()
def api_check():
    data = request.get_json(silent=True) or {}
    ids = [parse_int(i.get("medicine_id")) for i in data.get("items", []) if parse_int(i.get("medicine_id"))]
    return jsonify(warnings=check_warnings(ids, parse_int(data.get("customer_id"))))


# ---------------------------------------------------------------- creating a sale

def _resolve_customer(db, data):
    customer_id = parse_int(data.get("customer_id"))
    if customer_id:
        if not query("SELECT id FROM customers WHERE id = ?", (customer_id,), one=True):
            raise SaleError(t("customer_not_found"))
        return customer_id
    new = data.get("new_customer") or {}
    name = str(new.get("name", "")).strip()
    if not name:
        return None
    cur = db.execute(
        "INSERT INTO customers (name, phone, allergies, created_at) VALUES (?, ?, ?, ?)",
        (name, str(new.get("phone", "")).strip(), str(new.get("allergies", "")).strip(), now()),
    )
    return cur.lastrowid


def _resolve_prescription(db, data, customer_id):
    rx_id = parse_int(data.get("prescription_id"))
    if rx_id:
        rx = query("SELECT * FROM prescriptions WHERE id = ?", (rx_id,), one=True)
        if rx is None or rx["customer_id"] != customer_id:
            raise SaleError(t("prescription_not_found"))
        return rx_id
    rx = data.get("prescription") or {}
    doctor = str(rx.get("doctor_name", "")).strip()
    issue_date = parse_date(rx.get("issue_date"))
    if not doctor or not issue_date:
        raise SaleError(t("prescription_required"))
    if issue_date > today():
        raise SaleError(t("prescription_future"))
    cur = db.execute(
        "INSERT INTO prescriptions (customer_id, doctor_name, doctor_license, facility, issue_date, notes, user_id, created_at)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (customer_id, doctor, str(rx.get("doctor_license", "")).strip(), str(rx.get("facility", "")).strip(),
         issue_date, str(rx.get("notes", "")).strip(), g.user["id"], now()),
    )
    return cur.lastrowid


def create_sale(data):
    """Validate a cart and record the sale, taking stock first-expiry-first-out."""
    items = {}
    for item in data.get("items", []):
        med_id, qty = parse_int(item.get("medicine_id")), parse_int(item.get("quantity"))
        if not med_id or not qty or qty <= 0:
            raise SaleError(t("invalid_number"))
        items[med_id] = items.get(med_id, 0) + qty
    if not items:
        raise SaleError(t("cart_empty"))

    method = data.get("payment_method")
    if method not in PAYMENT_METHODS:
        raise SaleError(t("choose_payment"))
    payment_ref = str(data.get("payment_ref", "")).strip()
    if method != "cash" and not payment_ref:
        raise SaleError(t("payment_ref_required"))

    marks = ",".join("?" * len(items))
    meds = {m["id"]: m for m in query(f"SELECT * FROM medicines WHERE active = 1 AND id IN ({marks})", list(items))}
    if len(meds) != len(items):
        raise SaleError(t("medicine_not_found"))

    needs_rx = [m["name"] for m in meds.values() if m["requires_prescription"]]
    if needs_rx and g.user["role"] == "cashier":
        raise SaleError(t("rx_needs_pharmacist").format(names=", ".join(needs_rx)))

    subtotal = round(sum(meds[mid]["unit_price"] * qty for mid, qty in items.items()), 2)
    discount = parse_float(data.get("discount"), 0) or 0
    if discount < 0 or discount > subtotal:
        raise SaleError(t("invalid_discount"))
    total = round(subtotal - discount, 2)

    db = get_db()
    try:
        customer_id = _resolve_customer(db, data)
        if needs_rx and not customer_id:
            raise SaleError(t("rx_needs_customer"))
        # Interaction + allergy checks (after the customer is known, even if just created).
        warnings = check_warnings(items.keys(), customer_id)
        if warnings:
            if g.user["role"] == "cashier":
                raise SaleError(t("warnings_need_pharmacist"))
            if not data.get("acknowledge"):
                db.rollback()
                return None, warnings
        rx_id = _resolve_prescription(db, data, customer_id) if needs_rx else None

        cur = db.execute(
            "INSERT INTO sales (branch_id, user_id, customer_id, prescription_id, subtotal, discount, total,"
            " payment_method, payment_ref, warnings, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (g.branch["id"], g.user["id"], customer_id, rx_id, subtotal, discount, total, method, payment_ref,
             "\n".join(w["message"] for w in warnings), now()),
        )
        sale_id = cur.lastrowid

        for med_id, qty in items.items():
            batches = query(
                "SELECT * FROM batches WHERE medicine_id = ? AND branch_id = ? AND quantity > 0 AND expiry_date >= ?"
                " ORDER BY expiry_date, id",
                (med_id, g.branch["id"], today()),
            )
            remaining = qty
            for batch in batches:
                if remaining == 0:
                    break
                take = min(remaining, batch["quantity"])
                updated = db.execute(
                    "UPDATE batches SET quantity = quantity - ? WHERE id = ? AND quantity >= ?", (take, batch["id"], take)
                )
                if updated.rowcount != 1:
                    raise SaleError(t("not_enough_stock_for").format(name=meds[med_id]["name"]))
                db.execute(
                    "INSERT INTO sale_items (sale_id, medicine_id, batch_id, quantity, unit_price, cost_price)"
                    " VALUES (?,?,?,?,?,?)",
                    (sale_id, med_id, batch["id"], take, meds[med_id]["unit_price"], batch["cost_price"]),
                )
                remaining -= take
            if remaining:
                raise SaleError(t("not_enough_stock_for").format(name=meds[med_id]["name"]))

        audit("sale_created", f"#{sale_id} total {total:.2f} {method}", commit=False)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return sale_id, []


@bp.route("/sales", methods=("POST",))
@login_required()
def sale_create():
    data = request.get_json(silent=True) or {}
    try:
        sale_id, warnings = create_sale(data)
    except SaleError as exc:
        return jsonify(error=str(exc)), 400
    if warnings:
        return jsonify(warnings=warnings, error=t("confirm_warnings")), 409
    return jsonify(id=sale_id, receipt=url_for("sales.receipt", sale_id=sale_id))


# ---------------------------------------------------------------- listing & receipts

@bp.route("/sales")
@login_required()
def sale_list():
    date_from = parse_date(request.args.get("from")) or today()
    date_to = parse_date(request.args.get("to")) or today()
    sql = ("SELECT s.*, u.full_name AS seller, c.name AS customer,"
           " (SELECT COALESCE(SUM(amount),0) FROM returns r WHERE r.sale_id = s.id) AS refunded"
           " FROM sales s JOIN users u ON u.id = s.user_id LEFT JOIN customers c ON c.id = s.customer_id"
           " WHERE s.branch_id = ? AND date(s.created_at) BETWEEN ? AND ?")
    params = [g.branch["id"], date_from, date_to]
    if g.user["role"] == "cashier":
        sql += " AND s.user_id = ?"
        params.append(g.user["id"])
    rows = query(sql + " ORDER BY s.id DESC", params)
    total = sum(r["total"] - r["refunded"] for r in rows)
    return render_template("sales/list.html", rows=rows, date_from=date_from, date_to=date_to, total=total)


def _get_sale(sale_id):
    sale = query(
        "SELECT s.*, u.full_name AS seller, c.name AS customer, c.phone AS customer_phone, b.name AS branch_name,"
        " p.doctor_name, p.facility, p.issue_date AS rx_date"
        " FROM sales s JOIN users u ON u.id = s.user_id JOIN branches b ON b.id = s.branch_id"
        " LEFT JOIN customers c ON c.id = s.customer_id LEFT JOIN prescriptions p ON p.id = s.prescription_id"
        " WHERE s.id = ?",
        (sale_id,), one=True,
    )
    if sale is None:
        abort(404)
    if g.user["role"] == "cashier" and sale["user_id"] != g.user["id"]:
        abort(403)
    items = query(
        "SELECT si.*, m.name, m.strength, m.form, bt.batch_no, bt.expiry_date FROM sale_items si"
        " JOIN medicines m ON m.id = si.medicine_id JOIN batches bt ON bt.id = si.batch_id"
        " WHERE si.sale_id = ? ORDER BY si.id",
        (sale_id,),
    )
    returns = query(
        "SELECT r.*, u.full_name FROM returns r LEFT JOIN users u ON u.id = r.user_id WHERE r.sale_id = ? ORDER BY r.id",
        (sale_id,),
    )
    return sale, items, returns


@bp.route("/sales/<int:sale_id>")
@login_required()
def sale_detail(sale_id):
    sale, items, returns = _get_sale(sale_id)
    return render_template("sales/detail.html", sale=sale, items=items, returns=returns)


@bp.route("/sales/<int:sale_id>/receipt")
@login_required()
def receipt(sale_id):
    sale, items, returns = _get_sale(sale_id)
    return render_template("sales/receipt.html", sale=sale, items=items, returns=returns)


@bp.route("/sales/<int:sale_id>/return", methods=("GET", "POST"))
@login_required("admin", "pharmacist")
def sale_return(sale_id):
    sale, items, _returns = _get_sale(sale_id)
    if request.method == "POST":
        chosen = []
        for item in items:
            qty = parse_int(request.form.get(f"qty_{item['id']}"), 0) or 0
            if qty < 0 or qty > item["quantity"] - item["returned_qty"]:
                flash(t("invalid_return_qty"), "error")
                return redirect(url_for("sales.sale_return", sale_id=sale_id))
            if qty:
                chosen.append((item, qty))
        if not chosen:
            flash(t("nothing_selected"), "error")
            return redirect(url_for("sales.sale_return", sale_id=sale_id))
        restock = 1 if request.form.get("restock") else 0
        reason = request.form.get("reason", "").strip()
        ratio = sale["total"] / sale["subtotal"] if sale["subtotal"] else 0
        amount = round(sum(item["unit_price"] * qty for item, qty in chosen) * ratio, 2)

        db = get_db()
        cur = db.execute(
            "INSERT INTO returns (sale_id, amount, reason, restocked, user_id, created_at) VALUES (?,?,?,?,?,?)",
            (sale_id, amount, reason, restock, g.user["id"], now()),
        )
        for item, qty in chosen:
            db.execute("INSERT INTO return_items (return_id, sale_item_id, quantity) VALUES (?,?,?)",
                       (cur.lastrowid, item["id"], qty))
            db.execute("UPDATE sale_items SET returned_qty = returned_qty + ? WHERE id = ?", (qty, item["id"]))
            if restock:
                db.execute("UPDATE batches SET quantity = quantity + ? WHERE id = ?", (qty, item["batch_id"]))
                db.execute(
                    "INSERT INTO stock_adjustments (batch_id, quantity_change, reason, notes, user_id, created_at)"
                    " VALUES (?, ?, 'return', ?, ?, ?)",
                    (item["batch_id"], qty, f"sale #{sale_id}", g.user["id"], now()),
                )
        audit("sale_returned", f"sale #{sale_id} refund {amount:.2f} restock={restock} {reason}", commit=False)
        db.commit()
        flash(t("return_done").format(amount=f"{amount:,.2f}"), "success")
        return redirect(url_for("sales.sale_detail", sale_id=sale_id))
    return render_template("sales/return.html", sale=sale, items=items)
