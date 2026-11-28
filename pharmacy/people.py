"""Customers / patients and prescriptions."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .auth import login_required
from .db import audit, get_db, now, query, today
from .i18n import translate as t
from .utils import parse_date, parse_int

bp = Blueprint("people", __name__)

CUSTOMER_FIELDS = ("name", "phone", "gender", "birth_date", "address", "allergies", "notes")


def _customer_form():
    data = {f: request.form.get(f, "").strip() for f in CUSTOMER_FIELDS}
    data["birth_date"] = parse_date(data["birth_date"]) or ""
    data["allergies"] = ", ".join(a.strip() for a in data["allergies"].split(",") if a.strip())
    return data


def _get_customer(customer_id):
    customer = query("SELECT * FROM customers WHERE id = ?", (customer_id,), one=True)
    if customer is None:
        abort(404)
    return customer


@bp.route("/customers")
@login_required()
def customers():
    q = request.args.get("q", "").strip()
    rows = query(
        "SELECT c.*, (SELECT COUNT(*) FROM sales s WHERE s.customer_id = c.id) AS visits FROM customers c"
        " WHERE c.name LIKE ? OR c.phone LIKE ? ORDER BY c.name COLLATE NOCASE LIMIT 200",
        (f"%{q}%", f"%{q}%"),
    )
    return render_template("people/customers.html", rows=rows, q=q)


@bp.route("/customers/new", methods=("GET", "POST"))
@login_required()
def customer_new():
    data = {}
    if request.method == "POST":
        data = _customer_form()
        if not data["name"]:
            flash(t("fill_required"), "error")
        else:
            cols = ", ".join(CUSTOMER_FIELDS)
            cur = get_db().execute(
                f"INSERT INTO customers ({cols}, created_at) VALUES ({','.join('?' * len(CUSTOMER_FIELDS))}, ?)",
                [data[f] for f in CUSTOMER_FIELDS] + [now()],
            )
            get_db().commit()
            audit("customer_created", f"#{cur.lastrowid} {data['name']}")
            flash(t("saved"), "success")
            return redirect(url_for("people.customer_detail", customer_id=cur.lastrowid))
    return render_template("people/customer_form.html", c=data)


@bp.route("/customers/<int:customer_id>/edit", methods=("GET", "POST"))
@login_required()
def customer_edit(customer_id):
    c = dict(_get_customer(customer_id))
    if request.method == "POST":
        data = _customer_form()
        if not data["name"]:
            flash(t("fill_required"), "error")
        else:
            sets = ", ".join(f"{f} = ?" for f in CUSTOMER_FIELDS)
            get_db().execute(f"UPDATE customers SET {sets} WHERE id = ?", [data[f] for f in CUSTOMER_FIELDS] + [customer_id])
            get_db().commit()
            audit("customer_updated", f"#{customer_id} {data['name']}")
            flash(t("saved"), "success")
            return redirect(url_for("people.customer_detail", customer_id=customer_id))
        c.update(data)
    return render_template("people/customer_form.html", c=c)


@bp.route("/customers/<int:customer_id>")
@login_required()
def customer_detail(customer_id):
    c = _get_customer(customer_id)
    history = query(
        "SELECT s.id AS sale_id, s.created_at, m.name, m.strength, si.quantity, si.returned_qty, si.unit_price"
        " FROM sales s JOIN sale_items si ON si.sale_id = s.id JOIN medicines m ON m.id = si.medicine_id"
        " WHERE s.customer_id = ? ORDER BY s.id DESC, si.id LIMIT 300",
        (customer_id,),
    )
    prescriptions = query("SELECT * FROM prescriptions WHERE customer_id = ? ORDER BY issue_date DESC", (customer_id,))
    return render_template("people/customer_detail.html", c=c, history=history, prescriptions=prescriptions)


# ---------------------------------------------------------------- prescriptions

@bp.route("/prescriptions")
@login_required()
def prescriptions():
    q = request.args.get("q", "").strip()
    rows = query(
        "SELECT p.*, c.name AS customer, (SELECT COUNT(*) FROM sales s WHERE s.prescription_id = p.id) AS sales"
        " FROM prescriptions p JOIN customers c ON c.id = p.customer_id"
        " WHERE c.name LIKE ? OR p.doctor_name LIKE ? OR p.facility LIKE ? ORDER BY p.id DESC LIMIT 200",
        (f"%{q}%", f"%{q}%", f"%{q}%"),
    )
    return render_template("people/prescriptions.html", rows=rows, q=q)


@bp.route("/prescriptions/new", methods=("GET", "POST"))
@login_required("admin", "pharmacist")
def prescription_new():
    customer_id = parse_int(request.values.get("customer_id"))
    customer = query("SELECT * FROM customers WHERE id = ?", (customer_id,), one=True) if customer_id else None
    data = {"issue_date": today()}
    if request.method == "POST":
        data = {f: request.form.get(f, "").strip() for f in ("doctor_name", "doctor_license", "facility", "issue_date", "notes")}
        issue_date = parse_date(data["issue_date"])
        if not customer or not data["doctor_name"] or not issue_date:
            flash(t("fill_required"), "error")
        elif issue_date > today():
            flash(t("prescription_future"), "error")
        else:
            cur = get_db().execute(
                "INSERT INTO prescriptions (customer_id, doctor_name, doctor_license, facility, issue_date, notes, user_id, created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (customer["id"], data["doctor_name"], data["doctor_license"], data["facility"], issue_date,
                 data["notes"], g.user["id"], now()),
            )
            get_db().commit()
            audit("prescription_created", f"#{cur.lastrowid} for {customer['name']} by {data['doctor_name']}")
            flash(t("saved"), "success")
            return redirect(url_for("people.prescription_detail", rx_id=cur.lastrowid))
    customers = query("SELECT id, name, phone FROM customers ORDER BY name COLLATE NOCASE LIMIT 500")
    return render_template("people/prescription_form.html", rx=data, customer=customer, customers=customers)


@bp.route("/prescriptions/<int:rx_id>")
@login_required()
def prescription_detail(rx_id):
    rx = query(
        "SELECT p.*, c.name AS customer, c.phone, c.allergies, u.full_name AS recorded_by FROM prescriptions p"
        " JOIN customers c ON c.id = p.customer_id LEFT JOIN users u ON u.id = p.user_id WHERE p.id = ?",
        (rx_id,), one=True,
    )
    if rx is None:
        abort(404)
    items = query(
        "SELECT s.id AS sale_id, s.created_at, m.name, m.strength, si.quantity FROM sales s"
        " JOIN sale_items si ON si.sale_id = s.id JOIN medicines m ON m.id = si.medicine_id"
        " WHERE s.prescription_id = ? ORDER BY s.id",
        (rx_id,),
    )
    return render_template("people/prescription_detail.html", rx=rx, items=items)
