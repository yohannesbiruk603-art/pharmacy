"""Database access helpers (SQLite, standard library only)."""
import os
import sqlite3
from datetime import date, datetime

import click
from flask import current_app, g

DEFAULT_SETTINGS = {
    "pharmacy_name": "ፋርማሲ",
    "address": "",
    "phone": "",
    "tin": "",
    "currency": "ብር",
    "expiry_warning_days": "90",
}

# A few well-documented interactions so the feature works out of the box.
# The administrator should review and extend this list.
SAMPLE_INTERACTIONS = [
    ("aspirin", "warfarin", "major", "Increased risk of serious bleeding."),
    ("ibuprofen", "warfarin", "major", "Increased risk of serious bleeding."),
    ("nitroglycerin", "sildenafil", "major", "Can cause a dangerous drop in blood pressure."),
    ("clarithromycin", "simvastatin", "major", "Raises statin levels; risk of muscle damage (rhabdomyolysis)."),
]


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today():
    return date.today().isoformat()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    cur.close()
    return (rows[0] if rows else None) if one else rows


def get_setting(key):
    row = query("SELECT value FROM settings WHERE key = ?", (key,), one=True)
    if row is None:
        return DEFAULT_SETTINGS.get(key, "")
    return row["value"]


def all_settings():
    data = dict(DEFAULT_SETTINGS)
    for row in query("SELECT key, value FROM settings"):
        data[row["key"]] = row["value"]
    return data


def audit(action, details="", user_id=None, commit=True):
    """Record who did what. Called after every change."""
    if user_id is None:
        user = g.get("user")
        user_id = user["id"] if user else None
    db = get_db()
    db.execute(
        "INSERT INTO audit_log (user_id, action, details, created_at) VALUES (?, ?, ?, ?)",
        (user_id, action, details, now()),
    )
    if commit:
        db.commit()


def init_db():
    db = get_db()
    with current_app.open_resource("schema.sql") as f:
        db.executescript(f.read().decode("utf8"))
    for key, value in DEFAULT_SETTINGS.items():
        db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (key, value))
    if not query("SELECT id FROM branches LIMIT 1"):
        db.execute("INSERT INTO branches (name) VALUES (?)", ("ዋና ቅርንጫፍ",))
    for a, b, sev, desc in SAMPLE_INTERACTIONS:
        db.execute(
            "INSERT OR IGNORE INTO interactions (generic_a, generic_b, severity, description) VALUES (?, ?, ?, ?)",
            (a, b, sev, desc),
        )
    db.commit()


def backup_to(path):
    """Write a consistent copy of the live database to `path`."""
    dest = sqlite3.connect(path)
    with dest:
        get_db().backup(dest)
    dest.close()


@click.command("init-db")
def init_db_command():
    """Create the tables (safe to run more than once)."""
    init_db()
    click.echo("Database ready.")


@click.command("backup")
@click.argument("folder", default="backups")
def backup_command(folder):
    """Save a dated copy of the database into FOLDER."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"pharmacy-{datetime.now():%Y%m%d-%H%M%S}.db")
    backup_to(path)
    click.echo(f"Backup saved: {path}")


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    app.cli.add_command(backup_command)
    with app.app_context():
        init_db()
