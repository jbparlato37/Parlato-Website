"""Checks for the AI connector (mcp_server.py) on a throwaway database.

    python3 -m unittest discover -s tests -v
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class McpTest(unittest.TestCase):
    def start(self, *flags):
        proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "mcp_server.py"), *flags],
            env=dict(os.environ, CRM_DATA_DIR=self.tmp.name),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(lambda: (proc.stdin.close(), proc.wait(),
                                 proc.stdout.close()))
        return proc

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.n = 0

    def rpc(self, proc, method, params=None):
        self.n += 1
        msg = {"jsonrpc": "2.0", "id": self.n, "method": method,
               "params": params or {}}
        proc.stdin.write(json.dumps(msg).encode() + b"\n")
        proc.stdin.flush()
        reply = json.loads(proc.stdout.readline())
        self.assertEqual(reply["id"], self.n)
        return reply

    def tool(self, proc, name, **args):
        r = self.rpc(proc, "tools/call", {"name": name, "arguments": args})
        res = r["result"]
        text = res["content"][0]["text"]
        return res.get("isError", False), (text if res.get("isError")
                                           else json.loads(text))

    def test_handshake_and_tools(self):
        p = self.start()
        r = self.rpc(p, "initialize", {"protocolVersion": "2025-03-26"})
        self.assertEqual(r["result"]["protocolVersion"], "2025-03-26")
        self.assertIn("tools", r["result"]["capabilities"])
        # A notification gets no reply; the next reply must be for the ping.
        p.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        self.assertEqual(self.rpc(p, "ping")["result"], {})
        names = {t["name"] for t in self.rpc(p, "tools/list")["result"]["tools"]}
        self.assertIn("crm_create", names)
        self.assertFalse(any("delete" in n for n in names))
        self.assertIn("error", self.rpc(p, "no/such"))

    def test_read_and_write(self):
        p = self.start()
        err, d = self.tool(p, "crm_create", table="contacts",
                           fields={"name": "Pat Example", "phone": "555-0100"})
        self.assertFalse(err, d)
        cid = d["record"]["id"]
        err, d = self.tool(p, "crm_create", table="properties",
                           fields={"name": "Sample Court", "units": 48,
                                   "county": "Hamilton"},
                           links={"owner": [cid]})
        self.assertFalse(err, d)
        pid = d["record"]["id"]
        self.assertEqual(d["links"]["owner"][0]["name"], "Pat Example")

        err, d = self.tool(p, "crm_find", q="sample court")
        self.assertEqual([(x["entity"], x["id"]) for x in d],
                         [("properties", pid)])
        err, d = self.tool(p, "crm_list", table="properties",
                           filters={"county": "Hamilton"}, min={"units": 40})
        self.assertEqual(d["total"], 1)
        err, d = self.tool(p, "crm_update", table="properties", id=pid,
                           fields={"units": 50})
        self.assertEqual(d["record"]["units"], 50)
        err, d = self.tool(p, "crm_add_note", table="properties", id=pid,
                           text="Roof replaced")
        self.assertFalse(err)
        err, d = self.tool(p, "crm_get", table="properties", id=pid)
        self.assertEqual(d["comments"][0]["body"], "Roof replaced")
        err, d = self.tool(p, "crm_sql",
                           sql="SELECT SUM(units) FROM properties")
        self.assertEqual(d["rows"], [[50.0]])
        err, d = self.tool(p, "crm_today")
        self.assertFalse(err)
        self.assertEqual(d["counts"]["properties"], 1)
        err, d = self.tool(p, "crm_overview")
        self.assertEqual(d["tables"]["contacts"]["records"], 1)

    def test_mistakes_are_reported(self):
        p = self.start()
        err, d = self.tool(p, "crm_create", table="contacts",
                           fields={"name": "X", "nope": 1})
        self.assertTrue(err)
        self.assertIn("Unknown field", d)
        err, d = self.tool(p, "crm_sql", sql="DELETE FROM contacts")
        self.assertTrue(err)
        err, d = self.tool(p, "crm_sql",
                           sql="WITH x AS (SELECT 1) INSERT INTO contacts "
                               "(name) VALUES ('bad')")
        self.assertTrue(err)
        err, d = self.tool(p, "crm_get", table="contacts", id=999)
        self.assertTrue(err)

    def test_read_only(self):
        p = self.start("--read-only")
        names = {t["name"] for t in self.rpc(p, "tools/list")["result"]["tools"]}
        self.assertEqual(names, {"crm_overview", "crm_find", "crm_list",
                                 "crm_get", "crm_today", "crm_sql"})
        err, d = self.tool(p, "crm_create", table="contacts",
                           fields={"name": "X"})
        self.assertTrue(err)


if __name__ == "__main__":
    unittest.main()
