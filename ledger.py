import json
import os
import sqlite3
import unicodedata
from contextlib import closing, contextmanager
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from time import time
from uuid import uuid4
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()
INDIA = ZoneInfo("Asia/Kolkata")
BUSY_TIMEOUT_MS = 5000
DRAFT_RETENTION_SECONDS = 24 * 60 * 60
DB = Path(os.getenv("UDHAAR_DB", str(Path(__file__).parent / "data" / "udhaar.sqlite3"))).resolve()
MARATHI_VOWEL_VARIANTS = str.maketrans("ीूईऊ", "िुइउ")


class LedgerError(ValueError):
    pass


def today():
    return datetime.now(INDIA).date()


def name_key(value):
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def label(value, maximum=90):
    value = " ".join(value.split()) if isinstance(value, str) else ""
    if not value or len(value) > maximum:
        raise LedgerError("नाव किंवा मजकूर तपासा.")
    return value


def number(value, places):
    try:
        raw = str(value).strip()
        if len(raw) > 24:
            raise ValueError
        amount = Decimal(raw)
        if not amount.is_finite() or not 0 < amount <= 1_000_000:
            raise ValueError
        if amount != amount.quantize(Decimal(10) ** -places):
            raise ValueError
        return amount
    except (InvalidOperation, ValueError):
        raise LedgerError("प्रमाण किंवा किंमत तपासा. शून्यापेक्षा मोठी संख्या द्या.") from None


def paise(value):
    return int(number(value, 2) * 100)


def day(value):
    if not value:
        return today().isoformat()
    try:
        parsed = date.fromisoformat(value)
        if parsed <= today() and parsed.isoformat() == value:
            return value
    except (ValueError, TypeError):
        pass
    raise LedgerError("तारीख YYYY-MM-DD स्वरूपात द्या. पुढील तारीख चालणार नाही.")


SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, alias TEXT NOT NULL,
    name_key TEXT NOT NULL, alias_key TEXT NOT NULL, UNIQUE(name_key, alias_key)
);
CREATE TABLE IF NOT EXISTS revisions (
    entry_id TEXT NOT NULL, version INTEGER NOT NULL, customer_id INTEGER NOT NULL REFERENCES customers,
    kind TEXT NOT NULL CHECK(kind IN ('purchase','repayment')), day TEXT NOT NULL,
    total INTEGER NOT NULL CHECK(total > 0), lines TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY(entry_id, version)
);
CREATE INDEX IF NOT EXISTS revision_customer ON revisions(customer_id, day);
CREATE VIEW IF NOT EXISTS entries AS
    SELECT r.* FROM revisions r WHERE r.version =
        (SELECT MAX(v.version) FROM revisions v WHERE v.entry_id = r.entry_id);
CREATE TABLE IF NOT EXISTS drafts (
    id TEXT PRIMARY KEY, room TEXT NOT NULL, payload TEXT NOT NULL,
    expires REAL NOT NULL, state TEXT NOT NULL, receipt TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS pending_room ON drafts(room) WHERE state = 'pending';
"""


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=BUSY_TIMEOUT_MS / 1000)
    db.row_factory = sqlite3.Row
    db.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize():
    with closing(connect()) as db:
        if db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
            db.execute("PRAGMA journal_mode = WAL").fetchone()
        db.executescript(SCHEMA)
        with db:
            db.execute("DELETE FROM drafts WHERE state IN ('pending', 'cancelled') AND expires < ?",
                       (time() - DRAFT_RETENTION_SECONDS,))


@contextmanager
def transaction():
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def customer(db, customer_id):
    if type(customer_id) is not int or customer_id <= 0:
        raise LedgerError("ग्राहक सापडला नाही.")
    row = db.execute("SELECT id, name, alias FROM customers WHERE id = ?", (customer_id,)).fetchone()
    if row is None:
        raise LedgerError("ग्राहक सापडला नाही.")
    return dict(row)


def customers(query="", *, spelling_variants=False):
    key = name_key(query)
    if spelling_variants:
        key = key.translate(MARATHI_VOWEL_VARIANTS)
    with closing(connect()) as db:
        rows = db.execute("""
            SELECT c.id, c.name, c.alias, c.name_key, c.alias_key,
                   COALESCE(SUM(CASE e.kind WHEN 'purchase' THEN e.total ELSE -e.total END),0) AS balance
            FROM customers c LEFT JOIN entries e ON e.customer_id = c.id
            GROUP BY c.id ORDER BY c.name_key, c.alias_key
        """).fetchall()
    def matches(stored):
        if spelling_variants:
            stored = stored.translate(MARATHI_VOWEL_VARIANTS)
        return key in stored

    return [{k: row[k] for k in ("id", "name", "alias", "balance")}
            for row in rows if matches(row["name_key"]) or matches(row["alias_key"])]


def entry_data(row):
    result = dict(row)
    result["lines"] = json.loads(result["lines"])
    return result


def entry(db, entry_id, customer_id):
    if not isinstance(entry_id, str) or not entry_id:
        raise LedgerError("या ग्राहकाची नोंद सापडली नाही.")
    row = db.execute("SELECT * FROM entries WHERE entry_id = ? AND customer_id = ?",
                     (entry_id, customer_id)).fetchone()
    if row is None:
        raise LedgerError("या ग्राहकाची नोंद सापडली नाही.")
    return entry_data(row)


def account(customer_id, month=None, recent_only=False):
    with closing(connect()) as db, db:
        db.execute("BEGIN")
        result = {"customer": customer(db, customer_id)}
        rows = [entry_data(row) for row in db.execute(
            "SELECT * FROM entries WHERE customer_id = ? ORDER BY day DESC, created_at DESC, entry_id",
            (customer_id,),
        )]
    def net(entries):
        return sum(row["total"] if row["kind"] == "purchase" else -row["total"] for row in entries)

    result["balance"] = net(rows)
    if month is None:
        result["entries"] = rows[:12] if recent_only else rows
        return result
    try:
        if date.fromisoformat(month + "-01").isoformat() != month + "-01":
            raise ValueError
    except (ValueError, TypeError):
        raise LedgerError("महिना YYYY-MM स्वरूपात द्या.") from None
    period = [row for row in rows if row["day"][:7] == month]
    opening = net(row for row in rows if row["day"][:7] < month)
    result.update(month=month, entries=period[:12] if recent_only else period, count=len(period),
                  opening=opening, closing=opening + net(period),
                  purchases=sum(r["total"] for r in period if r["kind"] == "purchase"),
                  repayments=sum(r["total"] for r in period if r["kind"] == "repayment"))
    return result


def history(customer_id, entry_id):
    with closing(connect()) as db:
        entry(db, entry_id, customer_id)
        return [entry_data(row) for row in db.execute(
            "SELECT * FROM revisions WHERE customer_id = ? AND entry_id = ? ORDER BY version DESC",
            (customer_id, entry_id),
        )]


def purchase_lines(items):
    if not isinstance(items, list) or not 1 <= len(items) <= 30:
        raise LedgerError("एक ते तीस वस्तू द्या.")
    lines = []
    for item in items:
        if not isinstance(item, dict):
            raise LedgerError("वस्तूचे तपशील तपासा.")
        quantity = number(item.get("quantity"), 3)
        price = paise(item.get("price"))
        basis = item.get("basis")
        if basis not in ("unit", "line"):
            raise LedgerError("किंमत प्रति एकक आहे की पूर्ण वस्तूची ते सांगा.")
        total = price if basis == "line" else int((quantity * price).quantize(Decimal("1"), ROUND_HALF_UP))
        if not 0 < total <= 100_000_000:
            raise LedgerError("वस्तूची एकूण किंमत तपासा.")
        lines.append(dict(name=label(item.get("name")), quantity=format(quantity, "f"),
                          unit=label(item.get("unit"), 24), price=price, basis=basis, total=total))
    return lines


def prepare(room, request):
    kind = request.get("kind")
    with transaction() as db:
        if kind == "customer":
            name = label(request.get("name"))
            alias = label(request["alias"]) if request.get("alias") else ""
            if db.execute("SELECT 1 FROM customers WHERE name_key=? AND alias_key=?",
                          (name_key(name), name_key(alias))).fetchone():
                raise LedgerError("या नावाची नोंद आहे. वेगळी ओळख द्या.")
            payload = dict(kind=kind, name=name, alias=alias)
        elif kind in ("purchase", "repayment", "correction"):
            buyer = customer(db, request.get("customer_id"))
            previous = None
            if kind == "correction":
                previous = entry(db, request.get("entry_id"), buyer["id"])
                if type(request.get("version")) is not int or request["version"] != previous["version"]:
                    raise LedgerError("नोंद बदलली आहे. ती पुन्हा उघडा.")
            action = previous["kind"] if previous else kind
            lines = purchase_lines(request.get("items")) if action == "purchase" else []
            total = sum(line["total"] for line in lines) if lines else paise(request.get("amount"))
            payload = dict(kind=kind, action=action, total=total, lines=lines, customer=buyer,
                           day=previous["day"] if previous else day(request.get("day")), previous=previous)
        else:
            raise LedgerError("नोंदीचा प्रकार तपासा.")
        db.execute("UPDATE drafts SET state='cancelled', expires=? WHERE room=? AND state='pending'",
                   (time(), room))
        draft_id = uuid4().hex
        db.execute("INSERT INTO drafts VALUES (?, ?, ?, ?, 'pending', NULL)",
                   (draft_id, room, json.dumps(payload), time() + 600))
    return {"id": draft_id, **payload}


def pending(room):
    with closing(connect()) as db:
        row = db.execute("SELECT id, payload FROM drafts WHERE room=? AND state='pending' AND expires>?",
                         (room, time())).fetchone()
    return {"id": row["id"], **json.loads(row["payload"])} if row else None


def cancel(room, draft_id):
    with transaction() as db:
        db.execute("UPDATE drafts SET state='cancelled', expires=? WHERE room=? AND id=? AND state='pending'",
                   (time(), room, draft_id))


def confirm(room, draft_id):
    with transaction() as db:
        draft = db.execute("SELECT * FROM drafts WHERE room=? AND id=?", (room, draft_id)).fetchone()
        if draft and draft["state"] == "saved":
            return json.loads(draft["receipt"])
        if not draft or draft["state"] != "pending" or draft["expires"] <= time():
            raise LedgerError("हा मसुदा उपलब्ध नाही. नवीन मसुदा तयार करा.")
        payload = json.loads(draft["payload"])
        if payload["kind"] == "customer":
            name, alias = payload["name"], payload["alias"]
            try:
                cursor = db.execute("INSERT INTO customers(name,alias,name_key,alias_key) VALUES (?,?,?,?)",
                                    (name, alias, name_key(name), name_key(alias)))
            except sqlite3.IntegrityError:
                raise LedgerError("या नावाची नोंद आधीच आहे.") from None
            saved = dict(id=draft_id, kind="customer", customer=customer(db, cursor.lastrowid))
        else:
            previous = payload["previous"]
            buyer = payload["customer"]
            entry_id = draft_id
            version = 1
            if previous:
                entry_id = previous["entry_id"]
                if entry(db, entry_id, buyer["id"])["version"] != previous["version"]:
                    raise LedgerError("नोंद बदलली आहे. ती पुन्हा उघडा.")
                version = previous["version"] + 1
            db.execute("INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?)",
                       (entry_id, version, buyer["id"], payload["action"], payload["day"],
                        payload["total"], json.dumps(payload["lines"]), datetime.now(INDIA).isoformat()))
            saved = dict(id=draft_id, kind=payload["kind"], customer=buyer, entry_id=entry_id,
                         version=version, total=payload["total"])
        db.execute("UPDATE drafts SET state='saved',receipt=? WHERE id=?", (json.dumps(saved), draft_id))
        return saved


def receipt(room, draft_id):
    with closing(connect()) as db:
        row = db.execute("SELECT receipt FROM drafts WHERE id=? AND room=? AND state='saved'",
                         (draft_id, room)).fetchone()
    return json.loads(row["receipt"]) if row else None
