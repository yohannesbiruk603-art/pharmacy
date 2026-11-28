"""Dashboard and reports."""
from datetime import date

from flask import Blueprint, g, render_template, request

from .auth import login_required
from .db import query, today
from .inventory import expired_batches, expiring_batches, low_stock
from .utils import parse_date

bp = Blueprint("reports", __name__, url_prefix="/reports")

PERIODS = {"day": "%Y-%m-%d", "month": "%Y-%m", "year": "%Y"}


@login_required()
def dashboard():
    branch_id = g.branch["id"]
    day = today()
    params = [branch_id, day]
    who = ""
    if g.user["role"] == "cashier":
        who = " AND s.user_id = ?"
        params.append(g.user["id"])
    summary = query(
        "SELECT COUNT(*) AS n, COALESCE(SUM(s.total), 0) AS total,"
        " COALESCE(SUM((SELECT SUM(amount) FROM returns r WHERE r.sale_id = s.id)), 0) AS refunds"
        f" FROM sales s WHERE s.branch_id = ? AND date(s.created_at) = ?{who}",
        params, one=True,
    )
    recent = query(
        "SELECT s.*, u.full_name AS seller, c.name AS customer FROM sales s JOIN users u ON u.id = s.user_id"
        f" LEFT JOIN customers c ON c.id = s.customer_id WHERE s.branch_id = ?{who}"
        " ORDER BY s.id DESC LIMIT 8",
        [branch_id] + params[2:],
    )
    debt = None
    if g.user["role"] == "admin":
        debt = query(
            "SELECT COALESCE((SELECT SUM(total) FROM purchases WHERE status = 'received'), 0)"
            " - COALESCE((SELECT SUM(amount) FROM supplier_payments), 0) AS v", one=True)["v"]
    return render_template(
        "dashboard.html",
        summary=summary,
        recent=recent,
        low=low_stock(branch_id),
        expiring=expiring_batches(branch_id),
        expired=expired_batches(branch_id),
        debt=debt,
    )


def _range():
    first = date.today().replace(day=1).isoformat()
    date_from = parse_date(request.args.get("from")) or first
    date_to = parse_date(request.args.get("to")) or today()
    if date_from > date_to:
        date_from, date_to = date_to, date_from
    return date_from, date_to


@bp.route("/")
@login_required("admin", "pharmacist")
def sales_report():
    date_from, date_to = _range()
    group = request.args.get("group", "day")
    fmt = PERIODS.get(group, PERIODS["day"])
    branch_id = g.branch["id"]
    base = (" FROM sales s WHERE s.branch_id = :branch AND date(s.created_at) BETWEEN :f AND :t")
    p = {"branch": branch_id, "f": date_from, "t": date_to, "fmt": fmt}

    periods = query(
        "SELECT strftime(:fmt, s.created_at) AS period, COUNT(*) AS n, SUM(s.subtotal) AS gross,"
        " SUM(s.discount) AS discount, SUM(s.total) AS total,"
        " SUM(COALESCE((SELECT SUM(amount) FROM returns r WHERE r.sale_id = s.id), 0)) AS refunds,"
        " SUM((SELECT COALESCE(SUM((si.quantity - si.returned_qty) * si.cost_price), 0) FROM sale_items si WHERE si.sale_id = s.id)) AS cost"
        + base + " GROUP BY period ORDER BY period",
        p,
    )
    rows = []
    totals = {"n": 0, "gross": 0, "discount": 0, "total": 0, "refunds": 0, "cost": 0, "net": 0, "profit": 0}
    for r in periods:
        row = dict(r)
        row["net"] = row["total"] - row["refunds"]
        row["profit"] = row["net"] - row["cost"]
        rows.append(row)
        for k in totals:
            totals[k] += row[k] or 0

    by_method = query(
        "SELECT s.payment_method, COUNT(*) AS n, SUM(s.total) AS total" + base + " GROUP BY s.payment_method", p)
    by_user = query(
        "SELECT u.full_name, COUNT(*) AS n, SUM(s.total) AS total FROM sales s JOIN users u ON u.id = s.user_id"
        " WHERE s.branch_id = :branch AND date(s.created_at) BETWEEN :f AND :t GROUP BY u.id ORDER BY total DESC", p)
    top = query(
        "SELECT m.name, m.strength, SUM(si.quantity - si.returned_qty) AS qty,"
        " SUM((si.quantity - si.returned_qty) * si.unit_price) AS revenue,"
        " SUM((si.quantity - si.returned_qty) * (si.unit_price - si.cost_price)) AS margin"
        " FROM sale_items si JOIN sales s ON s.id = si.sale_id JOIN medicines m ON m.id = si.medicine_id"
        " WHERE s.branch_id = :branch AND date(s.created_at) BETWEEN :f AND :t"
        " GROUP BY m.id HAVING qty > 0 ORDER BY qty DESC LIMIT 20", p)
    return render_template("reports/sales.html", rows=rows, totals=totals, by_method=by_method, by_user=by_user,
                           top=top, date_from=date_from, date_to=date_to, group=group)


@bp.route("/losses")
@login_required("admin", "pharmacist")
def losses_report():
    """Expired and damaged stock."""
    date_from, date_to = _range()
    p = {"branch": g.branch["id"], "f": date_from, "t": date_to}
    writeoffs = query(
        "SELECT a.*, b.batch_no, b.expiry_date, b.cost_price, m.name, m.strength, u.full_name,"
        " -a.quantity_change * b.cost_price AS value"
        " FROM stock_adjustments a JOIN batches b ON b.id = a.batch_id JOIN medicines m ON m.id = b.medicine_id"
        " LEFT JOIN users u ON u.id = a.user_id"
        " WHERE b.branch_id = :branch AND a.reason IN ('damaged', 'expired') AND date(a.created_at) BETWEEN :f AND :t"
        " ORDER BY a.id DESC", p)
    unsold_returns = query(
        "SELECT r.*, s.id AS sale_id, u.full_name FROM returns r JOIN sales s ON s.id = r.sale_id"
        " LEFT JOIN users u ON u.id = r.user_id"
        " WHERE s.branch_id = :branch AND r.restocked = 0 AND date(r.created_at) BETWEEN :f AND :t ORDER BY r.id DESC", p)
    expired_now = expired_batches(g.branch["id"])
    totals = {
        "damaged": sum(w["value"] for w in writeoffs if w["reason"] == "damaged"),
        "expired": sum(w["value"] for w in writeoffs if w["reason"] == "expired"),
        "expired_now": sum(b["quantity"] * b["cost_price"] for b in expired_now),
    }
    return render_template("reports/losses.html", writeoffs=writeoffs, unsold_returns=unsold_returns,
                           expired_now=expired_now, totals=totals, date_from=date_from, date_to=date_to)
