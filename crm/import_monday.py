#!/usr/bin/env python3
"""Copy the monday.com boards into the local CRM database.

    python3 import_monday.py --dry-run     read monday, show counts, write nothing
    python3 import_monday.py               import (records already imported are left alone)
    python3 import_monday.py --refresh     also overwrite imported records with monday's values

It asks for your monday API token (monday: profile picture, Developers,
My access tokens). The token is used for this run only and is never saved.
You can also set it in the MONDAY_TOKEN environment variable.

Safe to run more than once: every record remembers its monday item id, so
nothing is duplicated. A backup of the database is taken first. The script
only reads from monday. It never changes anything there.
"""
import argparse
import getpass
import json
import os
import sys
import time
import urllib.error
import urllib.request

import server
from schema import ENTITIES, REL, field

API = "https://api.monday.com/v2"
PAGE = 100

# One entry per monday board.
#   fields: CRM field -> monday column ids, first one with a value wins
#   links:  monday connect-boards column id -> (relation, which side this item is)
# Columns not listed here are kept under "Other imported columns" on the record.
PROPERTY_FIELDS = {
    "units": ["numbers__1"], "class": ["property_type"],
    "type": ["label4__1"], "source": ["contract_type"],
    "property_name": ["text_mksfma0a"],
    "property_address": ["text_mkpk2q99", "property_address", "property_street2__1"],
    "city": ["text_mkpk8cjp", "city32__1"],
    "county": ["text_mkwdmz77", "text_mm1jfqg5"],
    "state": ["text_mkpkc43h", "text_mm0wy8ar"],
    "zip": ["text_mkpk2jz6", "text_mm0w63a3"],
    "parcel_id": ["text__1", "text_mkpk63ma"],
    "year_built": ["year_built__1"], "rsf": ["property_sqft"],
    "last_sale_date": ["date__1"], "last_sale_price": ["property_price"],
    "recorded_buyer": ["text6__1"], "recorded_seller": ["text5__1"],
    "seller": ["text_1_mkmevv4v"],
    "owner_name_1": ["text_mkpk9fc6"], "owner_name_2": ["text_mkpkbd1j"],
    "owner_address_1": ["text_mkpknspv"], "owner_address_2": ["text_mkpksg79"],
    "owner_city": ["text_mkpkn74g"], "owner_state": ["text_mkpkp2x1"],
    "owner_zip": ["text_mkpkyxcj"],
    "av_2024": ["assessed_value6__1"],
    "av_2025": ["numeric_mm28ag47", "numeric_mm783zk6", "numeric_mm78xzed"],
    "av_2026": ["numeric_mm78frq6", "numeric_mm78vd6x"],
    "dup_check": ["color_mm74b3g3", "color_mm74pf48"],
    "notes": ["notes__1"],
}
PROPERTY_LINKS = {
    "property_contact": ("owner", "a"),
    "board_relation_mm4cq7jb": ("seller", "a"),
}
BOARDS = [
    dict(id=7438872313, name="MULTIFAMILY CONTACTS", entity="contacts",
         fields={
             "phone": ["contact_phone"], "email": ["contact_email"],
             "type": ["contact_type"], "alt_email": ["contact_notes"],
             "alt_phone": ["text6__1"], "first_name": ["text_mkm7h5w6"],
             "middle_name": ["text49__1"], "last_name": ["text_1_mkm7prac"],
             "company": ["text_mkmmwzad"], "title": ["text_mkvz5c03"],
             "mailing_address": ["text_mkrr1hz"],
             "home_address": ["text0__1"], "office_address": ["text5__1"],
             "alt_address": ["text_mm59g7p6"],
             "phone_verified": ["boolean_mm3dknnj"],
             "email_verified": ["boolean_mm3dyr4c"],
         },
         links={"contact_property": ("owner", "b"),
                "board_relation_mm78n6te": ("owner", "b")}),
    dict(id=7438872333, name="CENTRAL & SOUTHERN INDIANA MULTIFAMILY",
         entity="properties", fields=PROPERTY_FIELDS, links=PROPERTY_LINKS,
         fixed={"market": "Central & Southern Indiana"}),
    dict(id=18425972628, name="NORTHERN INDIANA AND MICHIGAN MULTIFAMILY",
         entity="properties", fields=PROPERTY_FIELDS, links=PROPERTY_LINKS,
         fixed={"market": "Northern Indiana & Michigan"}),
    dict(id=18431380107, name="KENTUCKY MULTIFAMILY", entity="properties",
         fields={
             "units": ["numeric_mm78gb43"], "class": ["color_mm78xd1w"],
             "type": ["color_mm78asep"], "source": ["color_mm786rc1"],
             "property_name": ["text_mm7872x"],
             "property_address": ["text_mm78kee5"], "city": ["text_mm78mn3r"],
             "county": ["text_mm787whk"], "state": ["text_mm78hp37"],
             "zip": ["text_mm788s1j"], "parcel_id": ["text_mm78mv5q"],
             "year_built": ["text_mm78m75c"], "rsf": ["numeric_mm786gtc"],
             "last_sale_date": ["date_mm78xpv1"],
             "last_sale_price": ["numeric_mm783k2g"],
             "recorded_buyer": ["text_mm78s2pz"],
             "av_2025": ["numeric_mm78tjrr"], "av_2026": ["numeric_mm7824c4"],
             "dup_check": ["color_mm78mcfm"], "notes": ["text_mm78a5qn"],
         },
         links={"board_relation_mm78h41c": ("owner", "a")},
         fixed={"market": "Kentucky"}),
    dict(id=8327048661, name="DEALFLOW", entity="dealflow",
         fields={
             "sale_price": ["numbers_mkmmq10v"], "sale_date": ["date_mm5q73z0"],
             "listed": ["date4"], "four_months_out": ["date_mkmjf74m"],
             "six_months_out": ["date_mkmj47sf"], "source": ["status_mkmnqasp"],
             "listing_firm": ["label_mkmj77y0"],
             "listing_broker": ["text_mkmj6ab4"],
             "list_price": ["numbers_mkmjc25m"],
             "going_in_cap": ["numbers_mkmjpq4r"], "notes": ["text_mkmmk3wq"],
         },
         links={"connect_boards_mkmj2pet": ("building", "a"),
                "board_relation_mm63q9gg": ("building", "a"),
                "board_relation_mm787382": ("building", "a"),
                "board_relation_mm4t3rcq": ("deal_seller", "a")}),
    dict(id=7438872309, name="PIPELINE", entity="pipeline",
         fields={"valuation": ["numbers_mkmjwnrq"],
                 "list_price": ["transaction_price"],
                 "status": ["transaction_status"]},
         links={"transaction_property": ("pipeline_property", "a"),
                "board_relation_mm63pdw9": ("pipeline_property", "a"),
                "board_relation_mm78kn7k": ("pipeline_property", "a"),
                "transaction_task": ("task_deal", "b")}),
    dict(id=18424346386, name="PROPERTY CALL LISTS", entity="calls",
         fields={"call_notes": ["long_text_mm5qtyaq"],
                 "priority": ["color_mm5q8pm"],
                 "assigned_to": ["multiple_person_mm5qd3ce"],
                 "call_status": ["color_mm5qew52"],
                 "next_follow_up": ["date_mm5qn40r"]},
         links={"board_relation_mm5q1n8s": ("call_property", "a"),
                "board_relation_mm78bbmc": ("call_property", "a")}),
    dict(id=18420697123, name="Follow-Up Tasks", entity="tasks", keep_group=False,
         fields={"priority": ["color_mm501z6t"], "source": ["dropdown_mm50zq4p"],
                 "due_date": ["date_mm50jp64"], "notes": ["long_text_mm50xm52"],
                 "status": ["color_mm50td1s"]},
         links={"board_relation_mm50w7zq": ("task_deal", "a"),
                "board_relation_mm50q0a0": ("task_building", "a"),
                "board_relation_mm787132": ("task_building", "a"),
                "board_relation_mm50ab1w": ("task_contact", "a")}),
    dict(id=18420697124, name="Activity Log", entity="activities", keep_group=False,
         fields={"follow_up_needed": ["boolean_mm5016r1"],
                 "type": ["color_mm50nkh0"], "outcome": ["color_mm50x8hj"],
                 "follow_up_note": ["text_mm50f4d7"], "date": ["date_mm50mw4w"],
                 "notes": ["long_text_mm50fenn"],
                 "follow_up_date": ["date_mm5083f3"]},
         links={"board_relation_mm507614": ("activity_deal", "a"),
                "board_relation_mm50zx8k": ("activity_contact", "a"),
                "board_relation_mm50k4h5": ("activity_building", "a"),
                "board_relation_mm78me7s": ("activity_building", "a")}),
]
# Column types that hold no data of their own (computed or pointing elsewhere).
SKIP_TYPES = {"mirror", "formula", "subtasks", "board_relation", "file",
              "creation_log", "last_updated", "button", "item_id"}

ITEM = """
  id name group { title }
  column_values {
    id type text value
    column { title }
    ... on BoardRelationValue { linked_item_ids }
  }
  updates(limit: 50) { text_body created_at }
"""
FIRST = ("query ($board: [ID!], $limit: Int!) { boards(ids: $board) { "
         "items_page(limit: $limit) { cursor items { %s } } } }" % ITEM)
NEXT = ("query ($cursor: String!, $limit: Int!) { "
        "next_items_page(cursor: $cursor, limit: $limit) "
        "{ cursor items { %s } } }" % ITEM)


def gql(token, query, variables):
    """One call to the monday API, waiting and retrying when rate limited."""
    body = json.dumps({"query": query, "variables": variables}).encode()
    for attempt in range(8):
        req = urllib.request.Request(API, data=body, headers={
            "Authorization": token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 401:
                sys.exit("monday rejected the token. Copy it again from "
                         "monday: profile picture, Developers, My access tokens.")
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(10 * (attempt + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            time.sleep(5 * (attempt + 1))
            continue
        errors = data.get("errors")
        if not errors:
            return data["data"]
        text = json.dumps(errors)
        if "omplexity" in text or "RATE_LIMIT" in text.upper():
            wait = 30
            for e in errors:
                wait = (e.get("extensions") or {}).get("retry_in_seconds") or wait
            print(f"    monday asked us to slow down, waiting {wait}s")
            time.sleep(int(wait) + 1)
            continue
        sys.exit("monday returned an error: " + text[:600])
    sys.exit("monday did not answer after several tries. Run the import "
             "again later, it will pick up where it left off.")


def fetch_items(token, board_id):
    data = gql(token, FIRST, {"board": [str(board_id)], "limit": PAGE})
    boards = data["boards"]
    if not boards:
        print("    board not found or no access, skipped")
        return
    page = boards[0]["items_page"]
    while True:
        yield from page["items"]
        if not page["cursor"]:
            return
        page = gql(token, NEXT, {"cursor": page["cursor"],
                                 "limit": PAGE})["next_items_page"]


def column_text(cv):
    """The plain value of a monday column."""
    raw = cv.get("value")
    if cv["type"] == "checkbox":
        try:
            return "1" if json.loads(raw or "{}").get("checked") in (True, "true") else ""
        except ValueError:
            return ""
    if cv["type"] == "email" and raw:
        try:
            return json.loads(raw).get("email") or cv.get("text") or ""
        except ValueError:
            pass
    text = (cv.get("text") or "").strip()
    if cv["type"] == "date":
        text = text[:10]
    return text


def convert(board, item):
    """monday item -> (field values, extra columns, links)."""
    entity = board["entity"]
    cols = {cv["id"]: cv for cv in item["column_values"]}
    values, extra = {"name": item["name"]}, {}
    if board.get("keep_group", True) and field(entity, "grp"):
        values["grp"] = (item.get("group") or {}).get("title")
    values.update(board.get("fixed", {}))
    won, raw = set(), {}
    for key, ids in board["fields"].items():
        f = field(entity, key)
        for cid in ids:
            text = column_text(cols[cid]) if cid in cols else ""
            if not text or key in raw:
                continue  # empty, or an earlier column already filled this field
            try:
                values[key] = server.clean(f, text)
            except server.ApiError:
                continue  # not a clean number or date: kept as text below
            raw[key] = text
            won.add(cid)
    links = []
    for cid, (rel, side) in board["links"].items():
        for other in (cols.get(cid) or {}).get("linked_item_ids") or []:
            links.append((rel, side, str(item["id"]), str(other)))
    # Everything else with a value is kept, so nothing is lost in the move.
    for cid, cv in cols.items():
        if cv["type"] in SKIP_TYPES or cid in won:
            continue
        text = column_text(cv)
        if not text or any(cid in ids and raw.get(key) == text
                           for key, ids in board["fields"].items()):
            continue
        title = (cv.get("column") or {}).get("title") or cid
        extra[f"{title} ({cid})" if title in extra else title] = text
    comments = [(u["text_body"].strip(), (u.get("created_at") or "")[:19])
                for u in item.get("updates") or [] if (u.get("text_body") or "").strip()]
    return values, extra, links, comments


def save_item(db, board, item, refresh):
    """Insert or update one record. Returns 'new', 'updated' or 'kept'."""
    entity = board["entity"]
    values, extra, links, comments = convert(board, item)
    mid = str(item["id"])
    row = db.execute(f'SELECT id FROM "{entity}" WHERE monday_id = ?',
                     [mid]).fetchone()
    values["extra"] = json.dumps(extra) if extra else None
    if row and not refresh:
        return "kept", links
    if row:
        sets = ", ".join(f'"{k}" = ?' for k in values)
        db.execute(f'UPDATE "{entity}" SET {sets}, updated_at = ? WHERE id = ?',
                   [*values.values(), server.now(), row["id"]])
        return "updated", links
    values["monday_id"] = mid
    # Automations already ran in monday for these, so do not run them again.
    if entity == "activities" and values.get("follow_up_needed"):
        values["followup_task"] = -1
    if entity == "dealflow":
        for col, mark in (("four_months_out", "check4_task"),
                          ("six_months_out", "check6_task")):
            if values.get(col) and values[col] <= server.today():
                values[mark] = -1
    rid = server.insert(db, entity, values)
    for body, created in comments:
        db.execute("INSERT INTO comments (entity, record_id, body, created_at) "
                   "VALUES (?, ?, ?, ?)", [entity, rid, body, created])
    return "new", links


def save_links(db, links):
    """Turn monday item ids into local links. Returns (made, unresolved)."""
    local = {}
    for entity in ENTITIES:
        for r in db.execute(f'SELECT id, monday_id FROM "{entity}" '
                            "WHERE monday_id IS NOT NULL"):
            local[r["monday_id"]] = (entity, r["id"])
    made = missing = 0
    for rel, side, this_id, other_id in links:
        a, b = (this_id, other_id) if side == "a" else (other_id, this_id)
        la, lb = local.get(a), local.get(b)
        if not la or not lb or la[0] != REL[rel]["a"] or lb[0] != REL[rel]["b"]:
            missing += 1
            continue
        cur = db.execute("INSERT OR IGNORE INTO links (rel, a_id, b_id) "
                         "VALUES (?, ?, ?)", [rel, la[1], lb[1]])
        made += cur.rowcount
    return made, missing


def run(token, dry_run=False, refresh=False, only=None):
    server.init_db()
    if not dry_run and os.path.getsize(server.DB_PATH) > 0:
        print("Backup saved:", server.backup_now())
    db = server.connect()
    all_links, totals = [], {}
    for board in BOARDS:
        if only and board["entity"] not in only:
            continue
        print(f"{board['name']} -> {ENTITIES[board['entity']]['label']}")
        counts = {"new": 0, "updated": 0, "kept": 0}
        for n, item in enumerate(fetch_items(token, board["id"]), 1):
            if dry_run:
                convert(board, item)
                counts["new"] += 1
            else:
                result, links = save_item(db, board, item, refresh)
                counts[result] += 1
                all_links += links
            if n % 500 == 0:
                db.commit()
                print(f"    {n:,} items read")
        db.commit()
        totals[board["name"]] = counts
        print("    " + ", ".join(f"{v:,} {k}" for k, v in counts.items() if v)
              if any(counts.values()) else "    no items")
    if dry_run:
        print("\nDry run finished. Nothing was written.")
    else:
        made, missing = save_links(db, all_links)
        db.commit()
        print(f"\nLinks created: {made:,}")
        if missing:
            print(f"Links skipped because the other record is on a board that "
                  f"was not imported: {missing:,}")
        print("Import finished. Start the CRM with: python3 server.py")
    db.close()
    return totals


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dry-run", action="store_true",
                    help="read from monday and report, write nothing")
    ap.add_argument("--refresh", action="store_true",
                    help="overwrite already imported records with monday's values")
    ap.add_argument("--only", nargs="+", choices=list(ENTITIES),
                    help="import only these tables")
    args = ap.parse_args()
    token = os.environ.get("MONDAY_TOKEN") or getpass.getpass(
        "monday API token (typing is hidden): ").strip()
    if not token:
        sys.exit("No token given.")
    run(token, args.dry_run, args.refresh, args.only)


if __name__ == "__main__":
    main()
