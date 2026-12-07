"""End-to-end checks against a real server on a throwaway database.

    python3 -m unittest discover -s tests -v
"""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8799
BASE = f"http://localhost:{PORT}"


def call(method, path, body=None, headers=None):
    data = json.dumps(body or {}).encode() if method != "GET" else None
    h = {"Content-Type": "application/json"} if data else {}
    h.update(headers or {})
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return r.status, json.loads(raw) if "json" in r.headers["Content-Type"] else raw
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


class CrmTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        env = dict(os.environ, CRM_DATA_DIR=cls.tmp.name)
        cls.proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "server.py"), "--port",
             str(PORT), "--no-browser"], env=env, stdout=subprocess.DEVNULL)
        for _ in range(50):
            try:
                urllib.request.urlopen(BASE + "/api/meta")
                return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("server did not start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait()
        cls.tmp.cleanup()

    def new(self, entity, **body):
        status, d = call("POST", f"/api/record/{entity}", body)
        self.assertEqual(status, 200, d)
        return d["record"]["id"]

    def test_property_contact_link_and_search(self):
        owner = self.new("contacts", name="Sample Owner LLC", type="Owner",
                         phone="317-555-0100")
        prop = self.new("properties", name="100 Sample St", units="24",
                        last_sale_price="$2,400,000", grp="Marion County 20+",
                        _links={"owner": [owner]})
        _, d = call("GET", f"/api/record/properties/{prop}")
        self.assertEqual(d["record"]["units"], 24)
        self.assertEqual(d["record"]["last_sale_price"], 2400000)
        self.assertEqual(d["links"]["owner"][0]["name"], "Sample Owner LLC")
        # The link shows from the contact's side too.
        _, c = call("GET", f"/api/record/contacts/{owner}")
        self.assertEqual(c["links"]["owner"][0]["id"], prop)
        _, lst = call("GET", "/api/list/properties?q=sample+st&min.units=20"
                             "&f.grp=Marion+County+20%2B")
        self.assertEqual(lst["total"], 1)
        self.assertEqual(lst["rows"][0]["_links"]["owner"][0]["id"], owner)
        _, none = call("GET", "/api/list/properties?min.units=25")
        self.assertEqual(none["total"], 0)
        _, meta = call("GET", "/api/meta")
        grp = [f for f in meta["entities"]["properties"]["fields"]
               if f["key"] == "grp"][0]
        self.assertIn("Marion County 20+", grp["options"])
        _, csv = call("GET", "/api/export/properties.csv")
        self.assertIn(b"Sample Owner LLC", csv)

    def test_activity_follow_up_creates_task(self):
        contact = self.new("contacts", name="Follow Up Person")
        act = self.new("activities", name="Intro call", type="Call",
                       follow_up_needed=True, follow_up_date="2030-01-15",
                       _links={"activity_contact": [contact]})
        _, tasks = call("GET", "/api/list/tasks?q=intro")
        self.assertEqual(tasks["total"], 1)
        task = tasks["rows"][0]
        self.assertEqual(task["source"], "Activity Follow-Up")
        self.assertEqual(task["due_date"], "2030-01-15")
        self.assertEqual(task["_links"]["task_contact"][0]["id"], contact)
        # Saving the activity again must not create a second task.
        call("PATCH", f"/api/record/activities/{act}", {"notes": "more"})
        _, tasks = call("GET", "/api/list/tasks?q=intro")
        self.assertEqual(tasks["total"], 1)

    def test_dealflow_dates_and_check_in_task(self):
        listed = (dt.date.today() - dt.timedelta(days=122)).isoformat()
        deal = self.new("dealflow", name="Check In Court", listed=listed,
                        grp="On Market Indiana")
        _, d = call("GET", f"/api/record/dealflow/{deal}")
        four = dt.date.fromisoformat(d["record"]["four_months_out"])
        self.assertLessEqual(abs((dt.date.today() - four).days), 3)
        self.assertGreater(d["record"]["six_months_out"],
                           dt.date.today().isoformat())
        for _ in range(2):  # second pass must not duplicate
            _, tasks = call("GET", "/api/list/tasks?q=check+in+court")
        self.assertEqual(tasks["total"], 1)
        self.assertEqual(tasks["rows"][0]["source"], "4-Month Listing Check")
        # An old listing does not flood the task list.
        self.new("dealflow", name="Ancient Arms", listed="2020-01-01")
        _, old = call("GET", "/api/list/tasks?q=ancient")
        self.assertEqual(old["total"], 0)

    def test_single_link_delete_and_validation(self):
        p1 = self.new("properties", name="One")
        p2 = self.new("properties", name="Two")
        c = self.new("calls", name="Call entry", _links={"call_property": [p1]})
        call("POST", "/api/link", {"rel": "call_property", "a_id": c, "b_id": p2})
        _, d = call("GET", f"/api/record/calls/{c}")
        self.assertEqual([x["id"] for x in d["links"]["call_property"]], [p2])
        call("DELETE", f"/api/record/properties/{p2}")
        _, d = call("GET", f"/api/record/calls/{c}")
        self.assertEqual(d["links"]["call_property"], [])
        self.assertEqual(call("POST", "/api/record/contacts", {"name": " "})[0], 400)
        self.assertEqual(call("PATCH", f"/api/record/properties/{p1}",
                              {"units": "many"})[0], 400)
        self.assertEqual(call("GET", "/api/record/nope/1")[0], 404)
        self.assertEqual(call("GET", "/api/list/properties?sort=id;drop")[0], 200)

    def test_find_bulk_and_call_logging(self):
        owner = self.new("contacts", name="Bulk Owner", phone="317-555-0111")
        props = [self.new("properties", name=f"Bulkton {i}", county="Bulk",
                          _links={"owner": [owner]}) for i in range(3)]
        _, found = call("GET", "/api/find?q=bulkton")
        self.assertEqual({x["entity"] for x in found}, {"properties"})
        self.assertEqual(len(found), 3)
        # Set a field on everything matching a filter.
        _, r = call("POST", "/api/bulk/properties", {
            "filter": {"f.county": "Bulk"}, "action": "set",
            "values": {"class": "Apartments"}})
        self.assertEqual(r["count"], 3)
        _, lst = call("GET", "/api/list/properties?f.class=Apartments&q=bulkton")
        self.assertEqual(lst["total"], 3)
        # Add to a call list twice: the second pass adds nothing.
        body = {"ids": props, "action": "call_list", "list": "Bulk calls"}
        self.assertEqual(call("POST", "/api/bulk/properties", body)[1]["count"], 3)
        _, again = call("POST", "/api/bulk/properties", body)
        self.assertEqual((again["count"], again["skipped"]), (0, 3))
        _, calls = call("GET", "/api/list/calls?f.grp=Bulk+calls")
        self.assertEqual(calls["total"], 3)
        entry = calls["rows"][0]
        self.assertEqual(entry["call_status"], "To Call")
        # Work one entry.
        _, d = call("GET", f"/api/record/calls/{entry['id']}")
        self.assertEqual(d["related"][0]["items"][0]["phone"], "317-555-0111")
        _, d = call("POST", f"/api/call/{entry['id']}", {
            "result": "Call back", "notes": "Try after lunch",
            "next_follow_up": "2031-02-03", "contact_id": owner})
        self.assertEqual(d["record"]["call_status"], "Follow Up")
        self.assertEqual(d["record"]["next_follow_up"], "2031-02-03")
        self.assertIn("Call back: Try after lunch", d["record"]["call_notes"])
        _, a = call("GET", f"/api/record/activities/{d['activity_id']}")
        self.assertEqual(a["record"]["outcome"], "Call Back")
        self.assertEqual(a["links"]["activity_contact"][0]["id"], owner)
        self.assertEqual(len(a["links"]["activity_building"]), 1)
        self.assertEqual(call("POST", f"/api/call/{entry['id']}",
                              {"result": "Shrug"})[0], 400)
        # Bulk delete removes the records and their links.
        _, r = call("POST", "/api/bulk/properties",
                    {"ids": props, "action": "delete"})
        self.assertEqual(r["count"], 3)
        _, c = call("GET", f"/api/record/contacts/{owner}")
        self.assertEqual(c["links"]["owner"], [])
        self.assertEqual(call("POST", "/api/bulk/properties",
                              {"action": "delete"})[0], 400)
        self.assertEqual(call("GET", "/api/help")[0], 200)

    def test_refuses_other_sites(self):
        body = {"name": "x"}
        self.assertEqual(call("POST", "/api/record/contacts", body,
                              {"Origin": "https://example.com"})[0], 403)
        self.assertEqual(call("POST", "/api/record/contacts", body,
                              {"Host": "evil.example"})[0], 403)
        self.assertEqual(call("POST", "/api/record/contacts", body,
                              {"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(call("GET", "/../server.py")[0], 404)

    def test_backup_and_comment(self):
        c = self.new("contacts", name="Noted")
        call("POST", "/api/comment", {"entity": "contacts", "record_id": c,
                                      "body": "Met at the property."})
        _, d = call("GET", f"/api/record/contacts/{c}")
        self.assertEqual(d["comments"][0]["body"], "Met at the property.")
        status, b = call("POST", "/api/backup")
        self.assertEqual(status, 200)
        self.assertTrue(os.path.exists(os.path.join(b["folder"], b["file"])))


if __name__ == "__main__":
    unittest.main()
