#!/usr/bin/env python3
"""Parlato CRM: a self-hosted CRM that runs on your own computer.

    python3 server.py            start, then open http://localhost:8765
    python3 server.py --port N   use another port
    python3 server.py --no-browser

Needs only Python 3.9 or newer. No packages to install, no internet, no
account. All data lives in one file: data/crm.db (SQLite).
"""
import argparse
import csv
import datetime as dt
import io
import json
import mimetypes
import os
import re
import sqlite3
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from schema import ENTITIES, PIPELINE_FEE_RATE, REL, RELATIONS, SQL_TYPES, field

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(ROOT, "static")
DATA = os.environ.get("CRM_DATA_DIR") or os.path.join(ROOT, "data")
DB_PATH = os.path.join(DATA, "crm.db")
BACKUPS = os.path.join(DATA, "backups")
KEEP_BACKUPS = 30

# Columns the app manages itself. Not shown as fields.
SYSTEM_COLUMNS = {
    "dealflow": ["check4_task", "check6_task"],
    "activities": ["followup_task"],
}
# Short second line shown under a linked record's name.
SUBTITLE = {
    "properties": ["units", "class", "city", "county"],
    "contacts": ["type", "phone", "email"],
    "dealflow": ["grp", "list_price"],
    "pipeline": ["grp", "status"],
    "calls": ["grp", "call_status"],
    "tasks": ["status", "due_date"],
    "activities": ["date", "type", "outcome"],
}
SEARCHABLE = ("text", "long", "select", "phone", "email")


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


# ---------------------------------------------------------------- database

def connect():
    db = sqlite3.connect(DB_PATH, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db():
    os.makedirs(DATA, exist_ok=True)
    db = connect()
    db.execute("PRAGMA journal_mode = WAL")
    for name, ent in ENTITIES.items():
        db.execute(
            f'CREATE TABLE IF NOT EXISTS "{name}" ('
            "id INTEGER PRIMARY KEY AUTOINCREMENT, monday_id TEXT UNIQUE, "
            "extra TEXT, created_at TEXT, updated_at TEXT)")
        have = {r["name"] for r in db.execute(f'PRAGMA table_info("{name}")')}
        for f in ent["fields"]:
            if f["key"] not in have:
                sql_type = SQL_TYPES.get(f["type"], "TEXT")
                db.execute(
                    f'ALTER TABLE "{name}" ADD COLUMN "{f["key"]}" {sql_type}')
        for col in SYSTEM_COLUMNS.get(name, []):
            if col not in have:
                db.execute(f'ALTER TABLE "{name}" ADD COLUMN "{col}" INTEGER')
        if field(name, "grp"):
            db.execute(f'CREATE INDEX IF NOT EXISTS "{name}_grp" '
                       f'ON "{name}" (grp)')
    db.execute(
        "CREATE TABLE IF NOT EXISTS links ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, rel TEXT NOT NULL, "
        "a_id INTEGER NOT NULL, b_id INTEGER NOT NULL, "
        "UNIQUE (rel, a_id, b_id))")
    db.execute("CREATE INDEX IF NOT EXISTS links_b ON links (rel, b_id)")
    db.execute(
        "CREATE TABLE IF NOT EXISTS comments ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, entity TEXT NOT NULL, "
        "record_id INTEGER NOT NULL, body TEXT NOT NULL, created_at TEXT)")
    db.execute("CREATE INDEX IF NOT EXISTS comments_rec "
               "ON comments (entity, record_id)")
    db.commit()
    db.close()


def backup_now(label=None):
    """Copy the database to data/backups. Returns the file name."""
    os.makedirs(BACKUPS, exist_ok=True)
    stamp = label or dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    name = f"crm-{stamp}.db"
    src = connect()
    dst = sqlite3.connect(os.path.join(BACKUPS, name))
    with dst:
        src.backup(dst)
    dst.close()
    src.close()
    files = sorted(f for f in os.listdir(BACKUPS) if f.endswith(".db"))
    for old in files[:-KEEP_BACKUPS]:
        os.remove(os.path.join(BACKUPS, old))
    return name


def daily_backup():
    today = dt.date.today().isoformat()
    if not os.path.exists(os.path.join(BACKUPS, f"crm-{today}.db")):
        backup_now(today)


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


def today():
    return dt.date.today().isoformat()


def add_months(iso, months):
    d = dt.date.fromisoformat(iso)
    month = d.month - 1 + months
    year, month = d.year + month // 12, month % 12 + 1
    for day in (d.day, 30, 29, 28):
        try:
            return dt.date(year, month, day).isoformat()
        except ValueError:
            continue


# ------------------------------------------------------------- validation

def entity_or_404(name):
    if name not in ENTITIES:
        raise ApiError(404, f"Unknown table: {name}")
    return ENTITIES[name]


def clean(f, value):
    """Coerce an incoming value to what the column stores."""
    if value is None:
        return None
    t = f["type"]
    if t == "bool":
        return 1 if value in (True, 1, "1", "true", "yes", "on") else 0
    if isinstance(value, str):
        value = value.strip()
        if value == "":
            return None
    if t in ("num", "money", "pct"):
        if isinstance(value, str):
            value = re.sub(r"[$,%\s]", "", value)
        try:
            return float(value)
        except (TypeError, ValueError):
            raise ApiError(400, f"{f['label']} must be a number")
    if t == "date":
        try:
            return dt.date.fromisoformat(str(value)[:10]).isoformat()
        except ValueError:
            raise ApiError(400, f"{f['label']} must be a date (YYYY-MM-DD)")
    return str(value)


def clean_fields(entity, body):
    out = {}
    for key, value in body.items():
        f = field(entity, key)
        if f:
            out[key] = clean(f, value)
    return out


def other_side(entity, rel_key):
    """For a relation seen from `entity`: (other entity, my column, theirs)."""
    r = REL.get(rel_key)
    if not r:
        raise ApiError(400, f"Unknown link: {rel_key}")
    if r["a"] == entity:
        return r["b"], "a_id", "b_id"
    if r["b"] == entity:
        return r["a"], "b_id", "a_id"
    raise ApiError(400, f"{rel_key} does not apply to {entity}")


def relations_of(entity):
    return [r for r in RELATIONS if entity in (r["a"], r["b"])]


def subtitle(entity, row):
    parts = []
    for key in SUBTITLE.get(entity, []):
        v = row[key]
        if v in (None, ""):
            continue
        t = field(entity, key)["type"]
        if t == "money":
            v = f"${v:,.0f}"
        elif key == "units":
            v = f"{v:g} units"
        parts.append(str(v))
    return " · ".join(parts)


# ---------------------------------------------------------------- queries

def build_where(entity, params):
    ent = ENTITIES[entity]
    where, args = [], []
    q = (params.get("q") or [""])[0].strip()
    if q:
        cols = [f["key"] for f in ent["fields"] if f["type"] in SEARCHABLE]
        for term in q.split()[:6]:
            like = "%" + term.replace("%", r"\%").replace("_", r"\_") + "%"
            where.append("(" + " OR ".join(
                f'"{c}" LIKE ? ESCAPE \'\\\'' for c in cols) + ")")
            args += [like] * len(cols)
    for key, values in params.items():
        prefix, _, name = key.partition(".")
        f = field(entity, name) if name else None
        if not f or not values[0] != "":
            continue
        v = values[0]
        if prefix == "f":
            if v == "(blank)":
                where.append(f'("{name}" IS NULL OR "{name}" = \'\')')
            else:
                where.append(f'"{name}" = ?')
                args.append(clean(f, v))
        elif prefix in ("min", "max"):
            where.append(f'"{name}" {">=" if prefix == "min" else "<="} ?')
            args.append(clean(f, v))
    return (" WHERE " + " AND ".join(where)) if where else "", args


def order_by(entity, sort):
    sort = sort or ENTITIES[entity].get("sort") or "name"
    desc = sort.startswith("-")
    f = field(entity, sort.lstrip("-"))
    if not f:
        return " ORDER BY id"
    col = f'"{f["key"]}"'
    nocase = "" if f["type"] in SQL_TYPES else " COLLATE NOCASE"
    return (f" ORDER BY ({col} IS NULL OR {col} = ''), {col}{nocase} "
            f"{'DESC' if desc else 'ASC'}, id")


def row_dict(entity, row):
    d = {"id": row["id"]}
    for f in ENTITIES[entity]["fields"]:
        d[f["key"]] = row[f["key"]]
    return d


def attach_links(db, entity, rows):
    """Add _links to each row: {relation: [{id, name, ...mirrored fields}]}."""
    if not rows:
        return
    wanted = {}
    for col in ENTITIES[entity]["columns"]:
        if col.startswith("@"):
            wanted.setdefault(col[1:], set())
        elif "." in col:
            rel, fld = col.split(".", 1)
            wanted.setdefault(rel, set()).add(fld)
    by_id = {r["id"]: r for r in rows}
    for r in rows:
        r["_links"], r["_link_counts"] = {}, {}
    marks = ",".join("?" * len(rows))
    for rel, fields in wanted.items():
        other, mine, theirs = other_side(entity, rel)
        cols = "".join(f', o."{c}"' for c in sorted(fields))
        sql = (f'SELECT l.{mine} AS _me, o.id, o.name{cols} FROM links l '
               f'JOIN "{other}" o ON o.id = l.{theirs} '
               f"WHERE l.rel = ? AND l.{mine} IN ({marks}) ORDER BY o.name")
        for x in db.execute(sql, [rel, *by_id]):
            item = dict(x)
            me = item.pop("_me")
            row = by_id[me]
            row["_link_counts"][rel] = row["_link_counts"].get(rel, 0) + 1
            shown = row["_links"].setdefault(rel, [])
            if len(shown) < 4:  # a list row only shows the first few
                shown.append(item)


def list_records(db, entity, params):
    entity_or_404(entity)
    where, args = build_where(entity, params)
    limit = min(int((params.get("limit") or ["50"])[0]), 1000)
    offset = max(int((params.get("offset") or ["0"])[0]), 0)
    total = db.execute(
        f'SELECT COUNT(*) FROM "{entity}"{where}', args).fetchone()[0]
    sql = (f'SELECT * FROM "{entity}"{where}'
           f"{order_by(entity, (params.get('sort') or [''])[0])} "
           "LIMIT ? OFFSET ?")
    rows = [row_dict(entity, r) for r in db.execute(sql, [*args, limit, offset])]
    attach_links(db, entity, rows)
    return {"total": total, "rows": rows}


def get_record(db, entity, rid):
    entity_or_404(entity)
    row = db.execute(f'SELECT * FROM "{entity}" WHERE id = ?', [rid]).fetchone()
    if not row:
        raise ApiError(404, "Record not found")
    rec = row_dict(entity, row)
    attach_links(db, entity, [rec])
    rec["extra"] = json.loads(row["extra"]) if row["extra"] else {}
    rec["created_at"], rec["updated_at"] = row["created_at"], row["updated_at"]
    links = {}
    for r in relations_of(entity):
        other, mine, theirs = other_side(entity, r["key"])
        sql = (f'SELECT o.* FROM links l JOIN "{other}" o ON o.id = l.{theirs} '
               f"WHERE l.rel = ? AND l.{mine} = ? ORDER BY o.name LIMIT 500")
        links[r["key"]] = [
            {"id": x["id"], "name": x["name"], "entity": other,
             "sub": subtitle(other, x)}
            for x in db.execute(sql, [r["key"], rid])]
    comments = [dict(c) for c in db.execute(
        "SELECT id, body, created_at FROM comments WHERE entity = ? "
        "AND record_id = ? ORDER BY id DESC", [entity, rid])]
    related = []
    if entity == "calls":
        # Who to call: owner contacts of the property on this call entry.
        owners = db.execute(
            "SELECT DISTINCT c.* FROM links lp JOIN links lo "
            "ON lo.rel = 'owner' AND lo.a_id = lp.b_id "
            "JOIN contacts c ON c.id = lo.b_id "
            "WHERE lp.rel = 'call_property' AND lp.a_id = ? ORDER BY c.name",
            [rid]).fetchall()
        related.append({"label": "Owner contacts", "items": [
            {"id": c["id"], "name": c["name"], "entity": "contacts",
             "sub": subtitle("contacts", c), "phone": c["phone"]}
            for c in owners]})
    return {"record": rec, "links": links, "comments": comments,
            "related": related}


def insert(db, entity, values):
    values = dict(values, created_at=now(), updated_at=now())
    cols = ", ".join(f'"{k}"' for k in values)
    marks = ", ".join("?" * len(values))
    cur = db.execute(f'INSERT INTO "{entity}" ({cols}) VALUES ({marks})',
                     list(values.values()))
    return cur.lastrowid


def set_links(db, entity, rid, links):
    for rel, ids in (links or {}).items():
        _, mine, theirs = other_side(entity, rel)
        if REL[rel].get("single") and mine == "a_id":
            db.execute("DELETE FROM links WHERE rel = ? AND a_id = ?",
                       [rel, rid])
        for oid in ids:
            db.execute(
                f"INSERT OR IGNORE INTO links (rel, {mine}, {theirs}) "
                "VALUES (?, ?, ?)", [rel, rid, int(oid)])


def create_record(db, entity, body):
    entity_or_404(entity)
    values = clean_fields(entity, body)
    if not values.get("name"):
        raise ApiError(400, "Name is required")
    rid = insert(db, entity, values)
    set_links(db, entity, rid, body.get("_links"))
    after_save(db, entity, rid, values)
    return get_record(db, entity, rid)


def update_record(db, entity, rid, body):
    entity_or_404(entity)
    values = clean_fields(entity, body)
    if "name" in values and not values["name"]:
        raise ApiError(400, "Name is required")
    if values:
        sets = ", ".join(f'"{k}" = ?' for k in values)
        cur = db.execute(
            f'UPDATE "{entity}" SET {sets}, updated_at = ? WHERE id = ?',
            [*values.values(), now(), rid])
        if cur.rowcount == 0:
            raise ApiError(404, "Record not found")
    after_save(db, entity, rid, values)
    return get_record(db, entity, rid)


def delete_record(db, entity, rid):
    entity_or_404(entity)
    db.execute(f'DELETE FROM "{entity}" WHERE id = ?', [rid])
    for r in relations_of(entity):
        _, mine, _ = other_side(entity, r["key"])
        db.execute(f"DELETE FROM links WHERE rel = ? AND {mine} = ?",
                   [r["key"], rid])
    db.execute("DELETE FROM comments WHERE entity = ? AND record_id = ?",
               [entity, rid])
    return {"ok": True}


# ------------------------------------------------------------ automations
# These reproduce the automations that ran on the monday boards.

def linked_ids(db, rel, a_id):
    return [r[0] for r in db.execute(
        "SELECT b_id FROM links WHERE rel = ? AND a_id = ?", [rel, a_id])]


def after_save(db, entity, rid, changed):
    if entity == "dealflow" and changed.get("listed"):
        # Listed date sets the 4 and 6 month check-in dates.
        fill = {k: add_months(changed["listed"], m)
                for k, m in (("four_months_out", 4), ("six_months_out", 6))
                if not changed.get(k)}
        for k, v in fill.items():
            db.execute(f'UPDATE dealflow SET "{k}" = ? WHERE id = ?', [v, rid])
    if entity == "activities":
        a = db.execute("SELECT * FROM activities WHERE id = ?", [rid]).fetchone()
        if a["follow_up_needed"] and not a["followup_task"]:
            # Follow-up needed creates a follow-up task with the same links.
            tid = insert(db, "tasks", dict(
                name=a["follow_up_note"] or a["name"], status="To Do",
                priority="Medium", source="Activity Follow-Up",
                due_date=a["follow_up_date"] or today(), notes=a["notes"]))
            for src, dst in (("activity_building", "task_building"),
                             ("activity_contact", "task_contact"),
                             ("activity_deal", "task_deal")):
                set_links(db, "tasks", tid, {dst: linked_ids(db, src, rid)})
            db.execute("UPDATE activities SET followup_task = ? WHERE id = ?",
                       [tid, rid])


def run_date_automations(db):
    """Create the 4 and 6 month check-in tasks when their date arrives.

    Only dates from the last 14 days count, so old listings (and a fresh
    import) do not flood the task list. Sold deals are skipped.
    """
    floor = (dt.date.today() - dt.timedelta(days=14)).isoformat()
    for months, col, mark in ((4, "four_months_out", "check4_task"),
                              (6, "six_months_out", "check6_task")):
        rows = db.execute(
            f'SELECT id, name, "{col}" AS due FROM dealflow '
            f'WHERE "{col}" BETWEEN ? AND ? AND "{mark}" IS NULL '
            "AND COALESCE(grp, '') NOT LIKE 'Sold%'",
            [floor, today()]).fetchall()
        for d in rows:
            tid = insert(db, "tasks", dict(
                name=f"{months}-Month Check-In: {d['name']}", status="To Do",
                priority="Medium", due_date=d["due"],
                source=f"{months}-Month Listing Check"))
            set_links(db, "tasks", tid, {
                "task_dealflow": [d["id"]],
                "task_building": linked_ids(db, "building", d["id"]),
                "task_contact": linked_ids(db, "deal_seller", d["id"])})
            db.execute(f'UPDATE dealflow SET "{mark}" = ? WHERE id = ?',
                       [tid, d["id"]])
    db.commit()


# ------------------------------------------------------------------ views

def meta(db):
    """Schema for the browser, with option lists widened by values in use."""
    entities = {}
    for name, ent in ENTITIES.items():
        e = {k: v for k, v in ent.items() if k != "fields"}
        e["fields"] = []
        for f in ent["fields"]:
            f = dict(f)
            if f["type"] == "select" or f.get("filter"):
                used = [r[0] for r in db.execute(
                    f'SELECT DISTINCT "{f["key"]}" FROM "{name}" '
                    f'WHERE "{f["key"]}" IS NOT NULL AND "{f["key"]}" != \'\' '
                    "ORDER BY 1 COLLATE NOCASE LIMIT 2000")]
                seed = f.get("options", [])
                f["options"] = seed + [u for u in used if u not in seed]
            e["fields"].append(f)
        e["count"] = db.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        entities[name] = e
    return {"entities": entities, "relations": RELATIONS,
            "fee_rate": PIPELINE_FEE_RATE, "today": today()}


def dashboard(db):
    run_date_automations(db)
    t = today()
    week = (dt.date.today() + dt.timedelta(days=7)).isoformat()
    open_tasks = "COALESCE(status, '') != 'Done'"

    def n(sql, *args):
        return db.execute(sql, args).fetchone()[0]

    tasks = [row_dict("tasks", r) for r in db.execute(
        f"SELECT * FROM tasks WHERE {open_tasks} AND due_date <= ? "
        "ORDER BY due_date, id LIMIT 25", [week])]
    attach_links(db, "tasks", tasks)
    calls = [row_dict("calls", r) for r in db.execute(
        "SELECT * FROM calls WHERE next_follow_up <= ? "
        "AND COALESCE(call_status, '') != 'Not Interested' "
        "ORDER BY next_follow_up, id LIMIT 25", [t])]
    recent = [row_dict("activities", r) for r in db.execute(
        "SELECT * FROM activities ORDER BY date DESC, id DESC LIMIT 8")]
    attach_links(db, "activities", recent)
    return {
        "counts": {e: n(f'SELECT COUNT(*) FROM "{e}"') for e in ENTITIES},
        "tasks_overdue": n(
            f"SELECT COUNT(*) FROM tasks WHERE {open_tasks} AND due_date < ?", t),
        "tasks_today": n(
            f"SELECT COUNT(*) FROM tasks WHERE {open_tasks} AND due_date = ?", t),
        "tasks_open": n(f"SELECT COUNT(*) FROM tasks WHERE {open_tasks}"),
        "calls_due": n("SELECT COUNT(*) FROM calls WHERE next_follow_up <= ? "
                       "AND COALESCE(call_status, '') != 'Not Interested'", t),
        "tasks": tasks, "calls": calls, "recent": recent,
        "pipeline": [dict(r) for r in db.execute(
            "SELECT COALESCE(grp, 'No stage') AS stage, COUNT(*) AS deals, "
            "SUM(list_price) AS list_price, SUM(valuation) AS valuation "
            "FROM pipeline GROUP BY 1")],
        "dealflow": [dict(r) for r in db.execute(
            "SELECT COALESCE(grp, 'No status') AS status, COUNT(*) AS deals "
            "FROM dealflow GROUP BY 1 ORDER BY 2 DESC")],
    }


def search(db, entity, q):
    entity_or_404(entity)
    where, args = build_where(entity, {"q": [q]})
    rows = db.execute(
        f'SELECT * FROM "{entity}"{where} ORDER BY name COLLATE NOCASE '
        "LIMIT 20", args)
    return [{"id": r["id"], "name": r["name"], "sub": subtitle(entity, r)}
            for r in rows]


def find(db, q, limit=8):
    """Search every table at once. Used by the search box and by AI tools."""
    out = []
    if not (q or "").strip():
        return out
    for entity in ENTITIES:
        where, args = build_where(entity, {"q": [q]})
        for r in db.execute(
                f'SELECT * FROM "{entity}"{where} ORDER BY name COLLATE NOCASE '
                "LIMIT ?", [*args, int(limit)]):
            out.append({"entity": entity, "id": r["id"], "name": r["name"],
                        "sub": subtitle(entity, r)})
    return out


def link_records(db, rel_key, a_id, b_id, remove=False):
    r = REL.get(rel_key)
    if not r:
        raise ApiError(400, f"Unknown link: {rel_key}")
    a_id, b_id = int(a_id), int(b_id)
    if remove:
        db.execute("DELETE FROM links WHERE rel = ? AND a_id = ? AND b_id = ?",
                   [r["key"], a_id, b_id])
        return {"ok": True}
    for table, rid in ((r["a"], a_id), (r["b"], b_id)):
        if not db.execute(f'SELECT 1 FROM "{table}" WHERE id = ?',
                          [rid]).fetchone():
            raise ApiError(404, f"No record {rid} in {table}")
    set_links(db, r["a"], a_id, {r["key"]: [b_id]})
    return {"ok": True}


def add_comment(db, entity, rid, text):
    entity_or_404(entity)
    text = str(text or "").strip()
    if not text:
        raise ApiError(400, "Note is empty")
    if not db.execute(f'SELECT 1 FROM "{entity}" WHERE id = ?',
                      [int(rid)]).fetchone():
        raise ApiError(404, "Record not found")
    db.execute("INSERT INTO comments (entity, record_id, body, created_at) "
               "VALUES (?, ?, ?, ?)", [entity, int(rid), text, now()])
    return {"ok": True}


def resolve_ids(db, entity, body):
    """Records a bulk action applies to: explicit ids, or a list filter."""
    if isinstance(body.get("ids"), list):
        return [int(i) for i in body["ids"]]
    flt = body.get("filter")
    if isinstance(flt, dict):
        where, args = build_where(
            entity, {k: [str(v)] for k, v in flt.items()})
        return [r[0] for r in db.execute(
            f'SELECT id FROM "{entity}"{where}', args)]
    raise ApiError(400, "Give ids or a filter")


def bulk(db, entity, body):
    """One action on many records: set fields, delete, or add to a call list."""
    entity_or_404(entity)
    ids = resolve_ids(db, entity, body)
    action = body.get("action")
    if action == "set":
        values = clean_fields(entity, body.get("values") or {})
        if not values or "name" in values:
            raise ApiError(400, "Choose a field to change")
        sets = ", ".join(f'"{k}" = ?' for k in values)
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            db.execute(
                f'UPDATE "{entity}" SET {sets}, updated_at = ? WHERE id IN '
                f'({",".join("?" * len(chunk))})',
                [*values.values(), now(), *chunk])
        if entity in ("dealflow", "activities"):
            for rid in ids:
                after_save(db, entity, rid, values)
        return {"count": len(ids)}
    if action == "delete":
        if len(ids) > 20:
            backup_now()  # a large delete is easy to regret
        for rid in ids:
            delete_record(db, entity, rid)
        return {"count": len(ids)}
    if action == "call_list":
        if entity != "properties":
            raise ApiError(400, "Only properties go on a call list")
        name = str(body.get("list") or "").strip()
        if not name:
            raise ApiError(400, "Name the call list")
        have = {r[0] for r in db.execute(
            "SELECT l.b_id FROM links l JOIN calls c ON c.id = l.a_id "
            "WHERE l.rel = 'call_property' AND c.grp = ?", [name])}
        added = 0
        for pid in ids:
            p = db.execute("SELECT name FROM properties WHERE id = ?",
                           [pid]).fetchone()
            if not p or pid in have:
                continue
            cid = insert(db, "calls", dict(
                name=p["name"], grp=name, call_status="To Call",
                priority=clean(field("calls", "priority"),
                               body.get("priority")) or "Medium"))
            set_links(db, "calls", cid, {"call_property": [pid]})
            added += 1
        return {"count": added, "skipped": len(ids) - added}
    raise ApiError(400, "Unknown action")


# Result of a call -> (call status, activity outcome).
CALL_RESULTS = {
    "No answer": ("Called", "No Answer"),
    "Left voicemail": ("Left Voicemail", "No Answer"),
    "Connected": ("Connected", None),
    "Interested": ("Connected", "Interested"),
    "Call back": ("Follow Up", "Call Back"),
    "Not interested": ("Not Interested", "Not Interested"),
}


def log_call(db, rid, body):
    """Record the result of working one call list entry.

    Updates the entry (status, next follow-up, dated line in the call notes)
    and writes the call to the activity log, linked to the property and, if
    given, the contact who was called.
    """
    call = db.execute("SELECT * FROM calls WHERE id = ?", [rid]).fetchone()
    if not call:
        raise ApiError(404, "Record not found")
    result = body.get("result")
    if result not in CALL_RESULTS:
        raise ApiError(400, "Result must be one of: " + ", ".join(CALL_RESULTS))
    status, outcome = CALL_RESULTS[result]
    notes = str(body.get("notes") or "").strip()
    follow = clean(field("calls", "next_follow_up"), body.get("next_follow_up"))
    line = f"{today()} {result}" + (f": {notes}" if notes else "")
    db.execute(
        "UPDATE calls SET call_status = ?, next_follow_up = ?, call_notes = ?, "
        "updated_at = ? WHERE id = ?",
        [status, follow, "\n".join(x for x in (line, call["call_notes"]) if x),
         now(), rid])
    aid = insert(db, "activities", dict(
        name=f"Call: {call['name']}", type="Call", outcome=outcome,
        date=today(), notes=notes or None))
    links = {"activity_building": linked_ids(db, "call_property", rid)}
    if body.get("contact_id"):
        cid = int(body["contact_id"])
        if db.execute("SELECT 1 FROM contacts WHERE id = ?", [cid]).fetchone():
            links["activity_contact"] = [cid]
    set_links(db, "activities", aid, links)
    return dict(get_record(db, "calls", rid), activity_id=aid)


def api_help():
    """A plain description of the HTTP API, for scripts and AI tools."""
    return {
        "about": "Parlato CRM local API. JSON in, JSON out. Only reachable "
                 "from this computer. Send Content-Type: application/json on "
                 "every request that is not a GET.",
        "tables": {name: {"label": e["label"],
                          "fields": {f["key"]: f["type"] for f in e["fields"]}}
                   for name, e in ENTITIES.items()},
        "links": {r["key"]: f'{r["a"]} (a_id) -> {r["b"]} (b_id)'
                  for r in RELATIONS},
        "endpoints": {
            "GET /api/meta": "Full schema with dropdown options and counts.",
            "GET /api/dashboard": "Tasks due, call follow-ups due, pipeline "
                                  "by stage, recent activity.",
            "GET /api/find?q=": "Search every table at once.",
            "GET /api/list/{table}": "Rows. Query: q, f.<field>=value or "
                "(blank), min.<field>, max.<field>, sort=<field> or -<field>, "
                "limit (max 1000), offset.",
            "GET /api/record/{table}/{id}": "One record with links and notes.",
            "POST /api/record/{table}": "Create. Body: fields, plus optional "
                                        '"_links": {link: [ids]}.',
            "PATCH /api/record/{table}/{id}": "Change the fields you send.",
            "DELETE /api/record/{table}/{id}": "Delete one record.",
            "POST /api/link, /api/unlink": 'Body: {"rel", "a_id", "b_id"}.',
            "POST /api/comment": 'Add a note. Body: {"entity", "record_id", '
                                 '"body"}.',
            "POST /api/call/{id}": "Log the result of a call list entry. "
                'Body: {"result": one of ' + ", ".join(CALL_RESULTS) +
                ', "notes", "next_follow_up", "contact_id"}.',
            "POST /api/bulk/{table}": 'Body: {"ids": [...]} or {"filter": '
                '{same keys as the list query}}, plus "action": "set" with '
                '"values", "delete", or "call_list" with "list" (properties).',
            "GET /api/export/{table}.csv": "Whole table as CSV.",
            "POST /api/backup": "Save a backup now.",
        },
    }


def export_csv(db, entity):
    """Every field, every imported extra column, and linked record names."""
    ent = entity_or_404(entity)
    rows = db.execute(f'SELECT * FROM "{entity}" ORDER BY id').fetchall()
    extras, extra_keys = {}, []
    for r in rows:
        if r["extra"]:
            extras[r["id"]] = json.loads(r["extra"])
            extra_keys += [k for k in extras[r["id"]] if k not in extra_keys]
    rels = relations_of(entity)
    linked = {}
    for r in rels:
        other, mine, theirs = other_side(entity, r["key"])
        for x in db.execute(
                f'SELECT l.{mine} AS me, o.name FROM links l JOIN "{other}" o '
                f"ON o.id = l.{theirs} WHERE l.rel = ?", [r["key"]]):
            linked.setdefault((r["key"], x["me"]), []).append(x["name"] or "")
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id"] + [f["label"] for f in ent["fields"]] + extra_keys +
               [r["a_label"] if r["a"] == entity else r["b_label"] for r in rels])
    for r in rows:
        ex = extras.get(r["id"], {})
        w.writerow([r["id"]] + [r[f["key"]] for f in ent["fields"]] +
                   [ex.get(k, "") for k in extra_keys] +
                   ["; ".join(linked.get((x["key"], r["id"]), [])) for x in rels])
    return out.getvalue()


# ------------------------------------------------------------------- http

class Handler(BaseHTTPRequestHandler):
    server_version = "ParlatoCRM/1.0"

    def log_message(self, *args):
        pass

    def send_body(self, status, body, ctype, extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data, status=200):
        self.send_body(status, json.dumps(data), "application/json")

    def guard(self):
        """Only answer this computer's own browser, on this app's address."""
        allowed = {f"localhost:{self.server.server_port}",
                   f"127.0.0.1:{self.server.server_port}"}
        if self.headers.get("Host") not in allowed:
            raise ApiError(403, "Open the CRM at http://localhost:%d"
                           % self.server.server_port)
        if self.command != "GET":
            origin = self.headers.get("Origin")
            if origin and origin.split("//")[-1] not in allowed:
                raise ApiError(403, "Cross-site request refused")
            if "application/json" not in self.headers.get("Content-Type", ""):
                raise ApiError(415, "JSON required")

    def body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 5_000_000:
            raise ApiError(413, "Too large")
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            raise ApiError(400, "Invalid JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "Invalid JSON")
        return data

    def handle_any(self):
        url = urlparse(self.path)
        try:
            self.guard()
            if not url.path.startswith("/api/"):
                if self.command != "GET":
                    raise ApiError(405, "Not allowed")
                return self.static(url.path)
            db = connect()
            try:
                result = self.api(db, url.path[5:].strip("/").split("/"),
                                  parse_qs(url.query))
                db.commit()
            finally:
                db.close()
            if result is not None:
                self.send_json(result)
        except ApiError as e:
            self.send_json({"error": e.message}, e.status)
        except (ValueError, TypeError, sqlite3.IntegrityError) as e:
            self.send_json({"error": str(e)}, 400)
        except Exception as e:  # keep the server alive, report the problem
            sys.stderr.write(f"Error on {self.path}: {e!r}\n")
            self.send_json({"error": "Something went wrong: %s" % e}, 500)

    do_GET = do_POST = do_PATCH = do_DELETE = handle_any

    def api(self, db, parts, params):
        m, head = self.command, parts[0]
        if m == "GET":
            if head == "meta":
                return meta(db)
            if head == "dashboard":
                return dashboard(db)
            if head == "list" and len(parts) == 2:
                if parts[1] == "tasks":
                    run_date_automations(db)
                return list_records(db, parts[1], params)
            if head == "record" and len(parts) == 3:
                return get_record(db, parts[1], int(parts[2]))
            if head == "find":
                return find(db, (params.get("q") or [""])[0])
            if head == "help":
                return api_help()
            if head == "search":
                return search(db, (params.get("entity") or [""])[0],
                              (params.get("q") or [""])[0])
            if head == "export" and len(parts) == 2:
                name = parts[1].removesuffix(".csv")
                self.send_body(200, "﻿" + export_csv(db, name),
                               "text/csv; charset=utf-8", {
                    "Content-Disposition":
                        f'attachment; filename="{name}-{today()}.csv"'})
                return None
        elif head == "record" and m == "POST" and len(parts) == 2:
            return create_record(db, parts[1], self.body())
        elif head == "record" and m == "PATCH" and len(parts) == 3:
            return update_record(db, parts[1], int(parts[2]), self.body())
        elif head == "record" and m == "DELETE" and len(parts) == 3:
            self.body()
            return delete_record(db, parts[1], int(parts[2]))
        elif m == "POST" and head in ("link", "unlink"):
            b = self.body()
            return link_records(db, b.get("rel"), b.get("a_id"), b.get("b_id"),
                                remove=head == "unlink")
        elif m == "POST" and head == "comment":
            b = self.body()
            return add_comment(db, b.get("entity"), b.get("record_id"),
                               b.get("body"))
        elif m == "POST" and head == "bulk" and len(parts) == 2:
            return bulk(db, parts[1], self.body())
        elif m == "POST" and head == "call" and len(parts) == 2:
            return log_call(db, int(parts[1]), self.body())
        elif m == "DELETE" and head == "comment" and len(parts) == 2:
            self.body()
            db.execute("DELETE FROM comments WHERE id = ?", [int(parts[1])])
            return {"ok": True}
        elif m == "POST" and head == "backup":
            self.body()
            db.commit()
            return {"file": backup_now(), "folder": BACKUPS}
        raise ApiError(404, "Not found")

    def static(self, path):
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        full = os.path.realpath(os.path.join(STATIC, rel))
        if not full.startswith(os.path.realpath(STATIC) + os.sep) \
                or not os.path.isfile(full):
            raise ApiError(404, "Not found")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if full.endswith(".woff2"):
            ctype = "font/woff2"
        with open(full, "rb") as fh:
            self.send_body(200, fh.read(), ctype)


def main():
    ap = argparse.ArgumentParser(description="Parlato CRM")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    init_db()
    daily_backup()
    db = connect()
    run_date_automations(db)
    db.close()
    # 127.0.0.1 only: the CRM is not reachable from other machines.
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError:
        sys.exit(f"Port {args.port} is busy. The CRM may already be running "
                 f"at http://localhost:{args.port}. To use another port: "
                 "python3 server.py --port 8766")
    url = f"http://localhost:{args.port}"
    print(f"Parlato CRM is running at {url}\nData file: {DB_PATH}\n"
          "Leave this window open. Press Ctrl+C to stop.")
    if not args.no_browser:
        threading.Timer(0.6, webbrowser.open, [url]).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
