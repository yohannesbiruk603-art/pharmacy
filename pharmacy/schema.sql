-- Pharmacy management system schema (SQLite)

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS branches (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    name    TEXT NOT NULL UNIQUE,
    address TEXT,
    phone   TEXT,
    active  INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    full_name     TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('admin', 'pharmacist', 'cashier')),
    branch_id     INTEGER REFERENCES branches(id),
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS medicines (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    name                  TEXT NOT NULL,          -- brand / trade name
    generic_name          TEXT NOT NULL,
    form                  TEXT,                   -- tablet, syrup, injection ...
    strength              TEXT,                   -- e.g. 500 mg
    manufacturer          TEXT,
    barcode               TEXT UNIQUE,
    unit_price            REAL NOT NULL DEFAULT 0, -- selling price per unit
    requires_prescription INTEGER NOT NULL DEFAULT 0,
    reorder_level         INTEGER NOT NULL DEFAULT 10,
    active                INTEGER NOT NULL DEFAULT 1,
    created_at            TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_medicines_name ON medicines(name);
CREATE INDEX IF NOT EXISTS idx_medicines_generic ON medicines(generic_name);

CREATE TABLE IF NOT EXISTS suppliers (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    phone      TEXT,
    email      TEXT,
    address    TEXT,
    tin        TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS purchases (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
    branch_id   INTEGER NOT NULL REFERENCES branches(id),
    invoice_no  TEXT,
    status      TEXT NOT NULL DEFAULT 'ordered' CHECK (status IN ('ordered', 'received', 'cancelled')),
    total       REAL NOT NULL DEFAULT 0,
    notes       TEXT,
    user_id     INTEGER REFERENCES users(id),
    created_at  TEXT NOT NULL,
    received_at TEXT
);

CREATE TABLE IF NOT EXISTS purchase_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_id INTEGER NOT NULL REFERENCES purchases(id) ON DELETE CASCADE,
    medicine_id INTEGER NOT NULL REFERENCES medicines(id),
    batch_no    TEXT,
    expiry_date TEXT,
    quantity    INTEGER NOT NULL CHECK (quantity > 0),
    cost_price  REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS supplier_payments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
    purchase_id INTEGER REFERENCES purchases(id),
    amount      REAL NOT NULL CHECK (amount > 0),
    method      TEXT,
    reference   TEXT,
    user_id     INTEGER REFERENCES users(id),
    created_at  TEXT NOT NULL
);

-- Stock lives in batches, per branch.
CREATE TABLE IF NOT EXISTS batches (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    medicine_id INTEGER NOT NULL REFERENCES medicines(id),
    branch_id   INTEGER NOT NULL REFERENCES branches(id),
    batch_no    TEXT,
    expiry_date TEXT NOT NULL,
    quantity    INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    cost_price  REAL NOT NULL DEFAULT 0,
    purchase_id INTEGER REFERENCES purchases(id),
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_batches_med_branch ON batches(medicine_id, branch_id);
CREATE INDEX IF NOT EXISTS idx_batches_expiry ON batches(expiry_date);

-- Damaged / expired write-offs, corrections and transfers.
CREATE TABLE IF NOT EXISTS stock_adjustments (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id        INTEGER NOT NULL REFERENCES batches(id),
    quantity_change INTEGER NOT NULL,
    reason          TEXT NOT NULL CHECK (reason IN ('damaged', 'expired', 'correction', 'transfer_out', 'transfer_in', 'opening', 'return')),
    notes           TEXT,
    user_id         INTEGER REFERENCES users(id),
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    phone      TEXT,
    gender     TEXT,
    birth_date TEXT,
    address    TEXT,
    allergies  TEXT,          -- comma separated
    notes      TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prescriptions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id    INTEGER NOT NULL REFERENCES customers(id),
    doctor_name    TEXT NOT NULL,
    doctor_license TEXT,
    facility       TEXT,
    issue_date     TEXT NOT NULL,
    notes          TEXT,
    user_id        INTEGER REFERENCES users(id),
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sales (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    branch_id       INTEGER NOT NULL REFERENCES branches(id),
    user_id         INTEGER NOT NULL REFERENCES users(id),
    customer_id     INTEGER REFERENCES customers(id),
    prescription_id INTEGER REFERENCES prescriptions(id),
    subtotal        REAL NOT NULL,
    discount        REAL NOT NULL DEFAULT 0,
    total           REAL NOT NULL,
    payment_method  TEXT NOT NULL CHECK (payment_method IN ('cash', 'telebirr', 'bank')),
    payment_ref     TEXT,
    warnings        TEXT,      -- interaction/allergy warnings that were acknowledged
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sales_created ON sales(created_at);

CREATE TABLE IF NOT EXISTS sale_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id      INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    medicine_id  INTEGER NOT NULL REFERENCES medicines(id),
    batch_id     INTEGER NOT NULL REFERENCES batches(id),
    quantity     INTEGER NOT NULL CHECK (quantity > 0),
    unit_price   REAL NOT NULL,
    cost_price   REAL NOT NULL,
    returned_qty INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS returns (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id    INTEGER NOT NULL REFERENCES sales(id),
    amount     REAL NOT NULL,
    reason     TEXT,
    restocked  INTEGER NOT NULL DEFAULT 1,
    user_id    INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS return_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    return_id    INTEGER NOT NULL REFERENCES returns(id) ON DELETE CASCADE,
    sale_item_id INTEGER NOT NULL REFERENCES sale_items(id),
    quantity     INTEGER NOT NULL CHECK (quantity > 0)
);

-- Drug-drug interactions, matched on generic names (lower case).
CREATE TABLE IF NOT EXISTS interactions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    generic_a   TEXT NOT NULL,
    generic_b   TEXT NOT NULL,
    severity    TEXT NOT NULL CHECK (severity IN ('minor', 'moderate', 'major')),
    description TEXT NOT NULL,
    UNIQUE (generic_a, generic_b)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER REFERENCES users(id),
    action     TEXT NOT NULL,
    details    TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at);
