#!/usr/bin/env python3
"""Lets Claude and other AI assistants read and update the Parlato CRM.

This is a Model Context Protocol (MCP) server. An AI app on this computer
starts it and talks to it over standard input and output. It works on the
same data/crm.db file as the CRM itself, whether or not the CRM window is
open. Nothing here uses the internet.

    python3 mcp_server.py               read and write
    python3 mcp_server.py --read-only   look, but change nothing

There is no tool that deletes records. See README.md for how to connect it.
Needs only Python 3.9 or newer.
"""
import argparse
import json
import pathlib
import sqlite3
import sys
import time

import server as crm
from schema import ENTITIES, RELATIONS, field

PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
TABLES = list(ENTITIES)
MAX_ROWS = 200


def table_prop():
    return {"type": "string", "enum": TABLES, "description": "Which table."}


TOOLS = [
    dict(
        name="crm_overview", write=False,
        description="Start here. Describes the CRM: every table, its fields "
                    "and dropdown values, the link types between tables, and "
                    "how many records each table holds.",
        inputSchema={"type": "object", "properties": {}}),
    dict(
        name="crm_find", write=False,
        description="Search every table at once by name, address, owner, "
                    "phone, email, or any text. Returns matching records "
                    "with their table and id. Use this first when you are "
                    "given a name and do not know which table it is in.",
        inputSchema={"type": "object", "required": ["q"], "properties": {
            "q": {"type": "string", "description": "Words to look for. "
                  "Every word must appear somewhere in the record."},
            "limit": {"type": "integer", "description":
                      "Matches per table. Default 8."}}}),
    dict(
        name="crm_list", write=False,
        description="List records from one table with optional search, "
                    "filters, sorting, and paging. Returns the total count "
                    "and the rows. Empty fields are left out of each row.",
        inputSchema={"type": "object", "required": ["table"], "properties": {
            "table": table_prop(),
            "q": {"type": "string", "description": "Text search."},
            "filters": {"type": "object", "description":
                        'Exact matches, for example {"county": "Hamilton"}. '
                        'Use "(blank)" to find records with no value.'},
            "min": {"type": "object", "description":
                    'Lower bounds, for example {"units": 50}.'},
            "max": {"type": "object", "description": "Upper bounds."},
            "sort": {"type": "string", "description":
                     "Field to sort by. Put - in front for descending."},
            "limit": {"type": "integer", "description":
                      f"Default 25, at most {MAX_ROWS}."},
            "offset": {"type": "integer"}}}),
    dict(
        name="crm_get", write=False,
        description="Read one record in full: all fields, linked records, "
                    "notes, and any extra imported columns.",
        inputSchema={"type": "object", "required": ["table", "id"],
                     "properties": {"table": table_prop(),
                                    "id": {"type": "integer"}}}),
    dict(
        name="crm_today", write=False,
        description="What needs attention now: overdue and upcoming tasks, "
                    "call follow-ups that are due, pipeline totals by stage, "
                    "and recent activity.",
        inputSchema={"type": "object", "properties": {}}),
    dict(
        name="crm_sql", write=False,
        description="Run one read-only SQL SELECT on the SQLite database, "
                    "for counts, sums, and questions the other tools cannot "
                    "answer. Tables are named as in crm_overview. Links are "
                    "in links(rel, a_id, b_id); notes are in "
                    "comments(entity, record_id, body, created_at). "
                    f"Returns at most {MAX_ROWS} rows. Cannot change data.",
        inputSchema={"type": "object", "required": ["sql"], "properties": {
            "sql": {"type": "string"}}}),
    dict(
        name="crm_create", write=True,
        description="Add a record. Give at least a name. Optionally link it "
                    "to existing records in the same call.",
        inputSchema={"type": "object", "required": ["table", "fields"],
                     "properties": {
            "table": table_prop(),
            "fields": {"type": "object", "description":
                       "Field keys and values, as listed by crm_overview. "
                       "Dates are YYYY-MM-DD."},
            "links": {"type": "object", "description":
                      'Link type to list of record ids, for example '
                      '{"task_contact": [12]}.'}}}),
    dict(
        name="crm_update", write=True,
        description="Change fields on one record. Only the fields you send "
                    "are changed. Send null to clear a field.",
        inputSchema={"type": "object", "required": ["table", "id", "fields"],
                     "properties": {"table": table_prop(),
                                    "id": {"type": "integer"},
                                    "fields": {"type": "object"}}}),
    dict(
        name="crm_link", write=True,
        description="Link two records, or remove a link. The link types and "
                    "which table is on the a side and the b side are listed "
                    "by crm_overview.",
        inputSchema={"type": "object",
                     "required": ["relation", "a_id", "b_id"], "properties": {
            "relation": {"type": "string",
                         "enum": [r["key"] for r in RELATIONS]},
            "a_id": {"type": "integer"}, "b_id": {"type": "integer"},
            "remove": {"type": "boolean", "description":
                       "True to remove the link instead of adding it."}}}),
    dict(
        name="crm_add_note", write=True,
        description="Add a dated note to any record.",
        inputSchema={"type": "object", "required": ["table", "id", "text"],
                     "properties": {"table": table_prop(),
                                    "id": {"type": "integer"},
                                    "text": {"type": "string"}}}),
    dict(
        name="crm_log_call", write=True,
        description="Record the result of a call list entry. Sets the call "
                    "status and next follow-up, adds a dated line to the "
                    "call notes, and writes the call to the activity log "
                    "linked to the property.",
        inputSchema={"type": "object", "required": ["call_id", "result"],
                     "properties": {
            "call_id": {"type": "integer",
                        "description": "Id of the record in the calls table."},
            "result": {"type": "string", "enum": list(crm.CALL_RESULTS)},
            "notes": {"type": "string"},
            "next_follow_up": {"type": "string", "description": "YYYY-MM-DD"},
            "contact_id": {"type": "integer", "description":
                           "The contact who was called, if known."}}}),
]


def compact(value):
    """Drop empty values so answers stay short."""
    if isinstance(value, dict):
        out = {k: compact(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v not in (None, "", [], {})}
    if isinstance(value, list):
        return [compact(v) for v in value]
    return value


def checked_fields(table, fields):
    if not isinstance(fields, dict):
        raise crm.ApiError(400, "fields must be an object")
    unknown = [k for k in fields if not field(table, k)]
    if unknown:
        known = ", ".join(f["key"] for f in ENTITIES[table]["fields"])
        raise crm.ApiError(400, f"Unknown field(s) for {table}: "
                           f"{', '.join(unknown)}. Fields are: {known}")
    return fields


def overview(db):
    m = crm.meta(db)
    tables = {}
    for name, e in m["entities"].items():
        fields = {}
        for f in e["fields"]:
            info = {"label": f["label"], "type": f["type"]}
            if f["type"] == "select" and f.get("options"):
                info["values"] = f["options"][:40]
                if len(f["options"]) > 40:
                    info["more_values"] = len(f["options"]) - 40
            fields[f["key"]] = info
        tables[name] = {"label": e["label"], "records": e["count"],
                        "fields": fields}
    return {
        "today": m["today"],
        "tables": tables,
        "links": [{"relation": r["key"], "a": r["a"], "b": r["b"],
                   "meaning": f'{r["a"]} record (a_id) has {r["a_label"]} in '
                              f'{r["b"]} (b_id)'} for r in RELATIONS],
        "notes": [
            "grp is the list, group, status, or stage a record sits in.",
            "Pipeline fee is list_price times %s." % m["fee_rate"],
            "Ticking follow_up_needed on an activity creates a follow-up "
            "task automatically.",
            "A dealflow listed date fills in the 4 and 6 month check-in "
            "dates automatically.",
        ],
    }


def run_sql(sql):
    sql = str(sql or "").strip().rstrip(";")
    if not sql.lower().startswith(("select", "with")):
        raise crm.ApiError(400, "Only SELECT statements are allowed")
    uri = pathlib.Path(crm.DB_PATH).resolve().as_uri() + "?mode=ro"
    db = sqlite3.connect(uri, uri=True, timeout=10)
    try:
        db.execute("PRAGMA query_only = ON")
        deadline = time.monotonic() + 10
        db.set_progress_handler(lambda: time.monotonic() > deadline, 10000)
        cur = db.execute(sql)
        cols = [c[0] for c in cur.description or []]
        rows = cur.fetchmany(MAX_ROWS + 1)
    except sqlite3.Error as e:
        raise crm.ApiError(400, f"SQL error: {e}")
    finally:
        db.close()
    return {"columns": cols, "rows": [list(r) for r in rows[:MAX_ROWS]],
            "truncated": len(rows) > MAX_ROWS}


def call_tool(db, name, a):
    if name == "crm_overview":
        return overview(db)
    if name == "crm_find":
        return crm.find(db, a.get("q", ""), min(int(a.get("limit") or 8), 50))
    if name == "crm_today":
        return compact(crm.dashboard(db))
    if name == "crm_sql":
        return run_sql(a.get("sql"))
    if name == "crm_log_call":
        return compact(crm.log_call(db, int(a["call_id"]), a))
    if name == "crm_link":
        return crm.link_records(db, a.get("relation"), a["a_id"], a["b_id"],
                                remove=bool(a.get("remove")))
    table = a.get("table")
    crm.entity_or_404(table)
    if name == "crm_list":
        params = {"limit": [str(min(int(a.get("limit") or 25), MAX_ROWS))],
                  "offset": [str(int(a.get("offset") or 0))]}
        for key in ("q", "sort"):
            if a.get(key):
                params[key] = [str(a[key])]
        for prefix, arg in (("f", "filters"), ("min", "min"), ("max", "max")):
            for k, v in checked_fields(table, a.get(arg) or {}).items():
                params[f"{prefix}.{k}"] = [str(v)]
        return compact(crm.list_records(db, table, params))
    if name == "crm_get":
        return compact(crm.get_record(db, table, int(a["id"])))
    if name == "crm_create":
        body = dict(checked_fields(table, a.get("fields")))
        body["_links"] = a.get("links") or {}
        return compact(crm.create_record(db, table, body))
    if name == "crm_update":
        if not a.get("fields"):
            raise crm.ApiError(400, "Nothing to change")
        return compact(crm.update_record(
            db, table, int(a["id"]), checked_fields(table, a["fields"])))
    if name == "crm_add_note":
        return crm.add_comment(db, table, a["id"], a.get("text"))
    raise crm.ApiError(404, f"Unknown tool: {name}")


def handle(msg, tools):
    """Answer one JSON-RPC message. Returns None for notifications."""
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:
        return None
    if method == "initialize":
        asked = (msg.get("params") or {}).get("protocolVersion")
        result = {
            "protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "parlato-crm", "version": "1.0"},
            "instructions": "Parlato CRM on this computer. Call crm_overview "
                            "first to learn the tables and fields.",
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [{k: v for k, v in t.items() if k != "write"}
                            for t in tools]}
    elif method == "tools/call":
        p = msg.get("params") or {}
        try:
            if p.get("name") not in {t["name"] for t in tools}:
                raise crm.ApiError(404, f"Unknown tool: {p.get('name')}")
            db = crm.connect()
            try:
                out = call_tool(db, p["name"], p.get("arguments") or {})
                db.commit()
            finally:
                db.close()
            result = {"content": [{"type": "text", "text": json.dumps(
                out, ensure_ascii=False)}]}
        except crm.ApiError as e:
            result = {"isError": True,
                      "content": [{"type": "text", "text": e.message}]}
        except Exception as e:  # report it to the assistant, keep running
            result = {"isError": True, "content": [
                {"type": "text", "text": f"{type(e).__name__}: {e}"}]}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {
            "code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main():
    ap = argparse.ArgumentParser(description="Parlato CRM for AI assistants")
    ap.add_argument("--read-only", action="store_true",
                    help="offer only the tools that read")
    args = ap.parse_args()
    tools = [t for t in TOOLS if not (args.read_only and t["write"])]
    # Standard output carries the protocol, so nothing else may print there.
    out, sys.stdout = sys.stdout.buffer, sys.stderr
    crm.init_db()
    for raw in sys.stdin.buffer:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None,
                     "error": {"code": -32700, "message": "Parse error"}}
        else:
            reply = handle(msg, tools) if isinstance(msg, dict) else None
        if reply is not None:
            out.write(json.dumps(reply).encode("utf-8") + b"\n")
            out.flush()


if __name__ == "__main__":
    main()
