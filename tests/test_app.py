import os
import re
from datetime import date, timedelta

import pytest

from pharmacy import create_app
from pharmacy.db import get_db
from pharmacy.i18n import TEXT

FUTURE = (date.today() + timedelta(days=400)).isoformat()
SOON = (date.today() + timedelta(days=30)).isoformat()
PAST = (date.today() - timedelta(days=5)).isoformat()


@pytest.fixture
def app(tmp_path):
    app = create_app({"DATABASE": str(tmp_path / "test.db"), "TESTING": True, "SECRET_KEY": "test", "CSRF_ENABLED": False})
    return app


@pytest.fixture
def client(app):
    c = app.test_client()
    c.post("/setup", data={"pharmacy_name": "ጤና ፋርማሲ", "full_name": "Owner", "username": "admin",
                          "password": "secret1", "confirm": "secret1"})
    return c


def login(client, username, password="secret1"):
    client.post("/logout")
    return client.post("/login", data={"username": username, "password": password})


def make_user(client, username, role):
    r = client.post("/admin/users/new", data={"username": username, "full_name": username.title(), "role": role,
                                             "branch_id": "1", "password": "secret1", "active": "on"})
    assert r.status_code == 302


def add_medicine(client, name, generic, price=10, rx=False, barcode=""):
    data = {"name": name, "generic_name": generic, "unit_price": str(price), "reorder_level": "5", "barcode": barcode}
    if rx:
        data["requires_prescription"] = "on"
    r = client.post("/medicines/new", data=data)
    assert r.status_code == 302, r.data
    return int(r.headers["Location"].rstrip("/").split("/")[-1])


def add_stock(client, med_id, qty, expiry=FUTURE, cost=5, batch="B1"):
    r = client.post(f"/medicines/{med_id}/stock", data={"quantity": qty, "expiry_date": expiry, "cost_price": cost, "batch_no": batch})
    assert r.status_code == 302


def stock_of(app, med_id):
    with app.app_context():
        return get_db().execute(
            "SELECT COALESCE(SUM(quantity),0) FROM batches WHERE medicine_id=? AND expiry_date >= date('now','localtime')",
            (med_id,)).fetchone()[0]


def sell(client, items, **extra):
    body = {"items": [{"medicine_id": m, "quantity": q} for m, q in items], "payment_method": "cash"}
    body.update(extra)
    return client.post("/sales", json=body)


# ------------------------------------------------------------------ setup & auth

def test_first_run_redirects_to_setup(app):
    c = app.test_client()
    assert c.get("/").headers["Location"].endswith("/setup")


def test_setup_then_login(client):
    assert client.get("/").status_code == 200
    login(client, "admin", "wrong")
    assert client.get("/").status_code == 302
    assert login(client, "admin").status_code == 302
    assert client.get("/").status_code == 200


def test_setup_cannot_be_rerun(client):
    client.post("/setup", data={"pharmacy_name": "x", "full_name": "x", "username": "evil", "password": "secret1", "confirm": "secret1"})
    login(client, "evil")
    assert client.get("/").status_code == 302


def test_csrf_required(tmp_path):
    app = create_app({"DATABASE": str(tmp_path / "c.db"), "TESTING": True, "SECRET_KEY": "t"})
    c = app.test_client()
    r = c.post("/setup", data={"pharmacy_name": "x", "full_name": "x", "username": "a", "password": "secret1", "confirm": "secret1"})
    assert r.status_code == 400
    c.get("/setup")
    with c.session_transaction() as s:
        token = s["csrf"]
    r = c.post("/setup", data={"csrf_token": token, "pharmacy_name": "x", "full_name": "x", "username": "a",
                               "password": "secret1", "confirm": "secret1"})
    assert r.status_code == 302


def test_open_redirect_blocked(client):
    client.post("/logout")
    r = client.post("/login?next=https://evil.example", data={"username": "admin", "password": "secret1"})
    assert r.headers["Location"] == "/"


def test_roles_enforced(client):
    make_user(client, "cash", "cashier")
    login(client, "cash")
    assert client.get("/pos").status_code == 200
    for url in ("/admin/users", "/reports/", "/purchases", "/suppliers", "/medicines/new", "/admin/backup"):
        assert client.get(url).status_code == 403, url


def test_disabled_user_cannot_login(client):
    make_user(client, "old", "pharmacist")
    client.post("/admin/users/2/edit", data={"username": "old", "full_name": "Old", "role": "pharmacist", "branch_id": "1"})
    login(client, "old")
    assert client.get("/").status_code == 302


def test_admin_cannot_demote_self(client):
    client.post("/admin/users/1/edit", data={"username": "admin", "full_name": "Owner", "role": "cashier", "branch_id": "1", "active": "on"})
    assert client.get("/admin/users").status_code == 200


# ------------------------------------------------------------------ inventory

def test_medicine_and_stock(app, client):
    mid = add_medicine(client, "Panadol", "Paracetamol", 5, barcode="123")
    add_stock(client, mid, 20)
    add_stock(client, mid, 7, expiry=PAST, batch="OLD")
    assert stock_of(app, mid) == 20
    page = client.get("/medicines").get_data(as_text=True)
    assert "Panadol" in page
    # duplicate barcode rejected
    client.post("/medicines/new", data={"name": "X", "generic_name": "y", "unit_price": "1", "barcode": "123"})
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM medicines").fetchone()[0] == 1


def test_alerts(client):
    a = add_medicine(client, "A", "a")
    add_stock(client, a, 2, expiry=SOON)
    b = add_medicine(client, "B", "b")
    add_stock(client, b, 50, expiry=PAST)
    client.get("/lang/en")
    page = client.get("/alerts").get_data(as_text=True)
    assert "Expired (1)" in page and "(1)" in page.split("Expiring within")[1][:20]
    assert "Low stock (2)" in page  # A has 2 left; B only has expired stock


def test_write_off_and_correction(app, client):
    mid = add_medicine(client, "A", "a")
    add_stock(client, mid, 10)
    with app.app_context():
        bid = get_db().execute("SELECT id FROM batches").fetchone()[0]
    client.post(f"/batches/{bid}/adjust", data={"reason": "damaged", "quantity": "3"})
    assert stock_of(app, mid) == 7
    client.post(f"/batches/{bid}/adjust", data={"reason": "correction", "quantity": "-2"})
    assert stock_of(app, mid) == 5
    client.post(f"/batches/{bid}/adjust", data={"reason": "damaged", "quantity": "99"})
    assert stock_of(app, mid) == 5
    assert "3" in client.get("/reports/losses").get_data(as_text=True)


def test_transfer_between_branches(app, client):
    client.post("/admin/branches", data={"name": "Piassa", "active": "1"})
    mid = add_medicine(client, "A", "a")
    add_stock(client, mid, 10)
    client.post("/batches/1/transfer", data={"branch_id": "2", "quantity": "4"})
    with app.app_context():
        rows = dict(get_db().execute("SELECT branch_id, SUM(quantity) FROM batches GROUP BY branch_id").fetchall())
    assert rows == {1: 6, 2: 4}
    client.post("/admin/switch-branch", data={"branch_id": "2"})
    assert sell(client, [(mid, 4)]).status_code == 200
    assert sell(client, [(mid, 1)]).status_code == 400


# ------------------------------------------------------------------ sales

def test_sale_uses_first_expiry_first(app, client):
    mid = add_medicine(client, "Amox", "Amoxicillin", 12)
    add_stock(client, mid, 5, expiry=FUTURE, cost=6, batch="LATE")
    add_stock(client, mid, 5, expiry=SOON, cost=4, batch="EARLY")
    add_stock(client, mid, 50, expiry=PAST, batch="EXPIRED")
    r = sell(client, [(mid, 7)], discount=4)
    assert r.status_code == 200, r.json
    with app.app_context():
        db = get_db()
        sale = db.execute("SELECT * FROM sales").fetchone()
        assert (sale["subtotal"], sale["discount"], sale["total"]) == (84, 4, 80)
        items = db.execute("SELECT b.batch_no, si.quantity, si.cost_price FROM sale_items si JOIN batches b ON b.id = si.batch_id ORDER BY si.id").fetchall()
        assert [tuple(i) for i in items] == [("EARLY", 5, 4), ("LATE", 2, 6)]
    assert stock_of(app, mid) == 3
    assert client.get(r.json["receipt"]).status_code == 200


def test_cannot_oversell_or_sell_expired(app, client):
    mid = add_medicine(client, "A", "a")
    add_stock(client, mid, 3)
    add_stock(client, mid, 100, expiry=PAST)
    r = sell(client, [(mid, 4)])
    assert r.status_code == 400
    assert stock_of(app, mid) == 3


def test_sale_validation(client):
    mid = add_medicine(client, "A", "a", 10)
    add_stock(client, mid, 3)
    assert sell(client, []).status_code == 400
    assert sell(client, [(mid, 1)], discount=50).status_code == 400
    assert sell(client, [(mid, 1)], payment_method="telebirr").status_code == 400
    assert sell(client, [(mid, 1)], payment_method="telebirr", payment_ref="TX1").status_code == 200
    assert sell(client, [(mid, -1)]).status_code == 400


def test_prescription_rules(app, client):
    rx = add_medicine(client, "Augmentin", "Amoxicillin + Clavulanic acid", 30, rx=True)
    add_stock(client, rx, 10)
    make_user(client, "cash", "cashier")
    # pharmacist/admin: needs customer + prescription
    assert sell(client, [(rx, 1)]).status_code == 400
    r = sell(client, [(rx, 1)], new_customer={"name": "Abebe", "phone": "0911"})
    assert r.status_code == 400  # no prescription details
    r = sell(client, [(rx, 1)], new_customer={"name": "Abebe"},
             prescription={"doctor_name": "Dr. Tigist", "issue_date": date.today().isoformat()})
    assert r.status_code == 200, r.json
    with app.app_context():
        sale = get_db().execute("SELECT * FROM sales").fetchone()
        assert sale["prescription_id"] and sale["customer_id"]
        # only one customer created despite the failed attempts
        assert get_db().execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 1
    # cashier blocked
    login(client, "cash")
    r = sell(client, [(rx, 1)], customer_id=1, prescription_id=1)
    assert r.status_code == 400


def test_interaction_warning_needs_acknowledgement(app, client):
    w = add_medicine(client, "Coumadin", "Warfarin")
    a = add_medicine(client, "Aspirin 81", "Aspirin")
    add_stock(client, w, 5)
    add_stock(client, a, 5)
    check = client.post("/api/check", json={"items": [{"medicine_id": w}, {"medicine_id": a}]}).json
    assert check["warnings"] and check["warnings"][0]["type"] == "interaction"
    r = sell(client, [(w, 1), (a, 1)])
    assert r.status_code == 409 and r.json["warnings"]
    assert stock_of(app, w) == 5
    r = sell(client, [(w, 1), (a, 1)], acknowledge=True)
    assert r.status_code == 200
    with app.app_context():
        assert "Coumadin" in get_db().execute("SELECT warnings FROM sales").fetchone()[0]


def test_allergy_warning(client):
    client.post("/customers/new", data={"name": "Sara", "allergies": "penicillin, sulfa"})
    m = add_medicine(client, "Pen V", "Phenoxymethylpenicillin")
    add_stock(client, m, 5)
    r = sell(client, [(m, 1)], customer_id=1)
    assert r.status_code == 409
    assert "penicillin" in r.json["warnings"][0]["message"]
    # also for a customer created at the till
    r = sell(client, [(m, 1)], new_customer={"name": "Kebede", "allergies": "penicillin"})
    assert r.status_code == 409


def test_cashier_cannot_override_warnings(client):
    make_user(client, "cash", "cashier")
    w = add_medicine(client, "W", "warfarin")
    a = add_medicine(client, "I", "ibuprofen")
    add_stock(client, w, 5)
    add_stock(client, a, 5)
    login(client, "cash")
    assert sell(client, [(w, 1), (a, 1)], acknowledge=True).status_code == 400


def test_return_restock_and_refund(app, client):
    mid = add_medicine(client, "A", "a", 10)
    add_stock(client, mid, 10)
    sell(client, [(mid, 4)], discount=8)  # total 32, ratio .8
    client.post("/sales/1/return", data={"qty_1": "2", "restock": "on", "reason": "wrong item"})
    assert stock_of(app, mid) == 8
    with app.app_context():
        assert get_db().execute("SELECT amount FROM returns").fetchone()[0] == 16
    # cannot return more than sold
    client.post("/sales/1/return", data={"qty_1": "3", "restock": "on"})
    assert stock_of(app, mid) == 8
    # not restocked -> stock unchanged, shows in losses
    client.post("/sales/1/return", data={"qty_1": "2"})
    assert stock_of(app, mid) == 8


def test_cashier_sees_only_own_sales(client):
    mid = add_medicine(client, "A", "a")
    add_stock(client, mid, 10)
    sell(client, [(mid, 1)])
    make_user(client, "cash", "cashier")
    login(client, "cash")
    assert client.get("/sales/1").status_code == 403


# ------------------------------------------------------------------ purchases & suppliers

def test_purchase_receive_and_supplier_debt(app, client):
    mid = add_medicine(client, "A", "a")
    client.post("/suppliers/new", data={"name": "EPSA"})
    r = client.post("/purchases/new", data={
        "supplier_id": "1", "invoice_no": "INV-1",
        "medicine_id": [str(mid), ""], "batch_no": ["P1", ""], "expiry_date": [FUTURE, ""],
        "quantity": ["100", ""], "cost_price": ["3.5", ""],
    })
    assert r.status_code == 302
    assert stock_of(app, mid) == 0  # ordered, not received
    client.post("/purchases/1/receive")
    assert stock_of(app, mid) == 100
    client.post("/purchases/1/receive")  # idempotent
    assert stock_of(app, mid) == 100
    client.post("/suppliers/1/pay", data={"amount": "150", "method": "bank"})
    with app.app_context():
        from pharmacy.purchases import BALANCE_SQL
        s = get_db().execute(BALANCE_SQL + " WHERE s.id = 1").fetchone()
        assert (s["purchased"], s["paid"]) == (350, 150)


def test_purchase_rejects_expired_lines(app, client):
    mid = add_medicine(client, "A", "a")
    client.post("/suppliers/new", data={"name": "S"})
    client.post("/purchases/new", data={"supplier_id": "1", "medicine_id": [str(mid)], "batch_no": ["x"],
                                        "expiry_date": [PAST], "quantity": ["5"], "cost_price": ["1"], "receive_now": "on"})
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM purchases").fetchone()[0] == 0


# ------------------------------------------------------------------ reports

def test_sales_report_profit(client):
    mid = add_medicine(client, "A", "a", 10)
    add_stock(client, mid, 10, cost=6)
    sell(client, [(mid, 5)])           # revenue 50, cost 30
    client.post("/sales/1/return", data={"qty_1": "1", "restock": "on"})  # refund 10, cost back 6
    page = client.get("/reports/?group=month").get_data(as_text=True)
    assert "40.00" in page   # net sales
    assert "24.00" in page   # cost
    assert "16.00" in page   # profit


# ------------------------------------------------------------------ every page, both languages

def test_all_pages_render(client):
    mid = add_medicine(client, "A", "a", 10, rx=True)
    add_stock(client, mid, 10)
    add_stock(client, mid, 3, expiry=PAST, batch="EXP")
    client.post("/customers/new", data={"name": "Sara"})
    client.post("/suppliers/new", data={"name": "S"})
    client.post("/prescriptions/new", data={"customer_id": "1", "doctor_name": "Dr X", "issue_date": date.today().isoformat()})
    sell(client, [(mid, 1)], customer_id=1, prescription_id=1)
    client.post("/purchases/new", data={"supplier_id": "1", "medicine_id": [str(mid)], "batch_no": ["x"],
                                        "expiry_date": [FUTURE], "quantity": ["5"], "cost_price": ["1"]})
    urls = ["/", "/pos", "/sales", "/sales/1", "/sales/1/receipt", "/sales/1/return", "/medicines", "/medicines?show=low",
            "/medicines/new", f"/medicines/{mid}", f"/medicines/{mid}/edit", "/alerts", "/customers", "/customers/new",
            "/customers/1", "/customers/1/edit", "/prescriptions", "/prescriptions/new", "/prescriptions/1",
            "/suppliers", "/suppliers/new", "/suppliers/1", "/suppliers/1/edit", "/purchases", "/purchases/new",
            "/purchases/1", "/reports/", "/reports/?group=year", "/reports/losses", "/admin/users", "/admin/users/new",
            "/admin/users/1/edit", "/admin/branches", "/admin/settings", "/admin/audit", "/admin/backup",
            "/admin/interactions", "/password", "/api/medicines?q=a", "/api/customers?q=s"]
    for lang in ("am", "en"):
        client.get(f"/lang/{lang}")
        for url in urls:
            r = client.get(url)
            assert r.status_code == 200, (lang, url, r.status_code)
            if r.mimetype == "text/html" and url != "/admin/audit":
                text = r.get_data(as_text=True)
                # no untranslated keys leaking (e.g. "new_sale")
                leaks = [k for k in re.findall(r">\s*([a-z]+_[a-z_]+)\s*<", text)]
                assert not leaks, (lang, url, leaks)


def test_every_translation_key_exists():
    root = os.path.join(os.path.dirname(__file__), "..", "pharmacy")
    used = set()
    for folder, _, files in os.walk(root):
        for f in files:
            if f.endswith((".html", ".py")):
                with open(os.path.join(folder, f), encoding="utf8") as fh:
                    used |= set(re.findall(r"\bt\(['\"]([a-z_0-9]+)['\"]\)", fh.read()))
    dynamic = {f"{p}{s}" for p, ss in {
        "role_": ("admin", "pharmacist", "cashier"),
        "pay_": ("cash", "telebirr", "bank", "cheque"),
        "reason_": ("damaged", "expired", "correction", "transfer_out", "transfer_in", "opening", "return"),
        "status_": ("ordered", "received", "cancelled"),
        "sev_": ("major", "moderate", "minor"),
        "by_": ("day", "month", "year"),
    }.items() for s in ss}
    from pharmacy.inventory import FORMS
    dynamic |= {f"form_{f}" for f in FORMS}
    missing = sorted((used | dynamic) - set(TEXT))
    assert not missing, missing


def test_backup_download(client):
    r = client.post("/admin/backup/download")
    assert r.status_code == 200
    assert r.data[:15] == b"SQLite format 3"


def test_audit_log_records_actions(client):
    add_medicine(client, "A", "a")
    page = client.get("/admin/audit").get_data(as_text=True)
    assert "medicine_created" in page and "setup" in page
