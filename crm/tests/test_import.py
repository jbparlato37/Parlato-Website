"""Importer checks using made-up monday responses (no network, no real data)."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.TemporaryDirectory()
os.environ["CRM_DATA_DIR"] = TMP.name

import import_monday as im  # noqa: E402
import server  # noqa: E402


def cv(cid, ctype, text, title="Col", value=None, linked=None):
    d = {"id": cid, "type": ctype, "text": text, "value": value,
         "column": {"title": title}}
    if linked is not None:
        d["linked_item_ids"] = linked
    return d


def item(iid, name, group, cols, updates=()):
    return {"id": iid, "name": name, "group": {"title": group},
            "column_values": cols,
            "updates": [{"text_body": u, "created_at": "2026-07-06T14:26:15.000Z"}
                        for u in updates]}


BOARD_ITEMS = {
    "7438872313": [item("c1", "Sample Holdings LLC", "Entities", [
        cv("contact_phone", "phone", "3175550100"),
        cv("contact_email", "email", "Office", value=json.dumps(
            {"email": "office@example.com", "text": "Office"})),
        cv("contact_type", "status", "Owner"),
        cv("boolean_mm3dknnj", "checkbox", "v", value='{"checked":true}'),
        cv("contact_property", "board_relation", None, linked=["p1"]),
    ], updates=["Prefers calls after 3."])],
    "7438872333": [
        item("p1", "100 Sample St", "Marion County 20+", [
            cv("numbers__1", "numbers", "24"),
            cv("property_type", "status", "403"),
            cv("property_price", "numbers", "2400000"),
            cv("date__1", "date", "2021-05-04"),
            cv("text_mkwdmz77", "text", "Marion"),
            cv("text_mm1jfqg5", "text", "Marion", "County Name"),
            cv("text_mm1jgabd", "text", "3 Star", "Star Rating"),
            cv("property_contact", "board_relation", None, linked=["c1"]),
            cv("formula__1", "formula", "", "Last Sale $/Door"),
        ]),
        item("p2", "200 Second Ave", "Marion County 4-9", [
            cv("numbers__1", "numbers", "6"),
            cv("year_built__1", "text", "1965"),
        ]),
    ],
    "8327048661": [item("d1", "100 Sample St", "On Market Indiana", [
        cv("date4", "date", "2020-01-10"),
        cv("date_mkmjf74m", "date", "2020-05-10"),
        cv("numbers_mkmjc25m", "numbers", "3000000"),
        cv("connect_boards_mkmj2pet", "board_relation", None, linked=["p1"]),
        cv("board_relation_mm4t3rcq", "board_relation", None, linked=["c1", "gone"]),
    ])],
    "18420697124": [item("a1", "Intro call", "This Week", [
        cv("boolean_mm5016r1", "checkbox", "v", value='{"checked":true}'),
        cv("color_mm50nkh0", "status", "Call"),
        cv("date_mm50mw4w", "date", "2026-07-06"),
        cv("board_relation_mm50zx8k", "board_relation", None, linked=["c1"]),
    ])],
}


def fake_gql(token, query, variables):
    """Serves each board in two pages to exercise the cursor."""
    if "board" in variables:
        items = BOARD_ITEMS.get(variables["board"][0], [])
        more = len(items) > 1
        return {"boards": [{"items_page": {
            "cursor": f"{variables['board'][0]}:1" if more else None,
            "items": items[:1]}}]}
    board, start = variables["cursor"].split(":")
    return {"next_items_page": {"cursor": None,
                                "items": BOARD_ITEMS[board][int(start):]}}


class ImportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        im.gql = fake_gql
        im.run("token")
        cls.db = server.connect()

    def one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    def test_fields_groups_and_extra(self):
        p = self.one("SELECT * FROM properties WHERE monday_id = 'p1'")
        self.assertEqual((p["units"], p["class"], p["county"], p["grp"], p["market"]),
                         (24, "403", "Marion", "Marion County 20+",
                          "Central & Southern Indiana"))
        self.assertEqual(p["last_sale_date"], "2021-05-04")
        # Unmapped column kept; duplicate of a mapped value is not repeated.
        self.assertEqual(json.loads(p["extra"]), {"Star Rating": "3 Star"})
        self.assertEqual(self.one("SELECT COUNT(*) FROM properties")[0], 2)
        c = self.one("SELECT * FROM contacts")
        self.assertEqual((c["email"], c["phone_verified"], c["grp"]),
                         ("office@example.com", 1, "Entities"))
        self.assertEqual(self.one("SELECT body FROM comments")[0],
                         "Prefers calls after 3.")

    def test_links_resolve_once(self):
        rels = sorted(r["rel"] for r in self.db.execute("SELECT rel FROM links"))
        # owner is linked from both boards but stored once; "gone" is skipped
        self.assertEqual(rels, ["activity_contact", "building", "deal_seller", "owner"])

    def test_no_duplicate_automation_tasks(self):
        a = self.one("SELECT followup_task FROM activities")
        d = self.one("SELECT check4_task, check6_task FROM dealflow")
        self.assertEqual((a[0], d[0], d[1]), (-1, -1, None))
        self.assertEqual(self.one("SELECT COUNT(*) FROM tasks")[0], 0)

    def test_rerun_keeps_local_edits_unless_refresh(self):
        self.db.execute("UPDATE properties SET units = 30 WHERE monday_id = 'p1'")
        self.db.commit()
        im.run("token")
        self.assertEqual(self.one("SELECT COUNT(*) FROM properties")[0], 2)
        self.assertEqual(self.one(
            "SELECT units FROM properties WHERE monday_id = 'p1'")[0], 30)
        im.run("token", refresh=True)
        self.assertEqual(self.one(
            "SELECT units FROM properties WHERE monday_id = 'p1'")[0], 24)
        self.assertEqual(self.one("SELECT COUNT(*) FROM links")[0], 4)


if __name__ == "__main__":
    unittest.main()
