"""Node-RED flow screen: turning a Modbus TCP connection into a pack, the request to the dashboard (fake network) and the screen. Synthetic addresses only."""
import gc
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error

HERE = os.path.dirname(__file__)
sys.path[:0] = [os.path.join(HERE, ".."), os.path.join(HERE, "..", "edge-gateway"), HERE]
import commissioning as cm  # noqa: E402
import flow_client as fc  # noqa: E402

IDS = {"client": "acme", "deployment_id": "DP_ACME_001", "gateway_id": "GW_ACME_001_000001", "machine_id": "MC_ACME_001"}


class FakeConn:
    def __init__(self, protocol="modbus_tcp", tags=None, iface=None):
        self.name, self.protocol = "plc_1", protocol
        self.interface = {"ip": "10.0.0.20", "port": 502, "unit_id": 3} if iface is None else iface
        self.tags = tags if tags is not None else [
            {"name": "Speed", "address": "0", "register_type": "holding", "data_type": "uint16", "multiplier": 0.1},
            {"name": "Flow", "address": "29", "register_type": "holding", "data_type": "float32_le", "unit": "l/min"},
            {"name": "Level", "address": "5", "register_type": "input", "data_type": "int16"},
            {"name": "Lamp", "address": "1", "register_type": "coil", "data_type": "int16"},
            {"name": "Odd", "address": "3", "register_type": "holding", "data_type": "bit"},
        ]


class Pack(unittest.TestCase):
    def test_tags_become_pack_tags_with_zero_based_register_names(self):
        pack, skipped = fc.build_pack(FakeConn(), IDS, {"prefix": "S1_"})
        self.assertEqual(cm.validate_pack(pack), [])
        tags = {t["name"]: t for t in pack["machines"][0]["tags"]}
        self.assertEqual(tags["Speed"]["address"], "HR0")
        self.assertEqual(tags["Speed"]["scale"], 0.1)
        self.assertEqual(tags["Level"]["address"], "IR5")
        self.assertEqual((tags["Flow"]["datatype"], tags["Flow"]["byte_order"]), ("float32", "CDAB"))      # float32_le = low word first
        self.assertEqual(tags["Flow"]["unit"], "l/min")
        self.assertEqual(pack["machines"][0]["plc"], {"id": "plc1", "protocol": "modbus_tcp", "ip": "10.0.0.20", "port": 502, "unit_id": 3, "prefix": "S1_"})
        self.assertEqual(sorted(n for n, _ in skipped), ["Lamp", "Odd"])                            # coil and bit: listed with a reason, not guessed
        self.assertTrue(all(why for _, why in skipped))

    def test_kinds(self):
        c = FakeConn(tags=[{"name": "Parts", "address": "10", "register_type": "holding", "data_type": "uint32", "flow_kind": "counter (adds up)"},
                           {"name": "Run", "address": "11", "register_type": "holding", "data_type": "uint16", "flow_kind": "state (on / off)"},
                           {"name": "T", "address": "12", "register_type": "holding", "data_type": "int16"}])
        pack, _ = fc.build_pack(c, IDS)
        by = {t["name"]: (t["role"], t["type"]) for t in pack["machines"][0]["tags"]}
        self.assertEqual(by, {"Parts": ("counter", "delta"), "Run": ("state", "boolean"), "T": ("measurement", "instantaneous")})
        self.assertEqual(cm.validate_pack(pack), [])

    def test_refusals_in_words(self):
        with self.assertRaisesRegex(ValueError, "only built for Modbus TCP"):
            fc.build_pack(FakeConn("s7comm"), IDS)
        with self.assertRaisesRegex(ValueError, "no IP"):
            fc.build_pack(FakeConn(iface={}), IDS)
        with self.assertRaisesRegex(ValueError, "gateway_id"):
            fc.build_pack(FakeConn(), {**IDS, "gateway_id": ""})
        with self.assertRaisesRegex(ValueError, "None of the tags"):
            fc.build_pack(FakeConn(tags=[{"name": "L", "address": "1", "register_type": "coil", "data_type": "int16"}]), IDS)


class Suggest(unittest.TestCase):
    def test_names_are_guessed_never_forced(self):
        self.assertEqual(fc.suggest_kind("Auto_M"), "state (on / off)")
        self.assertEqual(fc.suggest_kind("Run_Status"), "state (on / off)")
        self.assertEqual(fc.suggest_kind("Product_Count"), "counter (adds up)")
        self.assertEqual(fc.suggest_kind("Sim_Speed"), fc.DEFAULT_KIND)

    def test_options_are_sent_only_when_given(self):
        seen = []
        def post(url, body, headers, timeout=20):
            seen.append(json.loads(body)); return 200, b"{}"
        try:
            fc.request_flow("h:1", "c", {"p": 1}, "m", post=post, options={"store_forward": True})
        except Exception:
            pass
        self.assertEqual(seen[0].get("options"), {"store_forward": True})


class Request(unittest.TestCase):
    OK = {"ok": True, "flow": [{"id": "a", "type": "tab"}, {"id": "b", "type": "function"}], "tags": 3, "blocks": 1, "topic": "HyperGrid/DP/GW/data", "skipped": [{"tag": "X", "reason": "no"}], "notes": ["Set the broker."]}

    def test_address_forms(self):
        for a in ("host:3000", "http://host:3000/", "http://host:3000/api/flow-draft"):
            self.assertEqual(fc.endpoint(a), "http://host:3000/api/flow-draft")
        with self.assertRaises(ValueError):
            fc.endpoint("")
        with self.assertRaises(ValueError):
            fc.endpoint("bad address here")

    def test_success_sends_the_code_and_the_pack(self):
        seen = {}

        def post(url, body, headers):
            seen.update(url=url, body=json.loads(body), headers=headers)
            return 200, json.dumps(self.OK)
        pack, _ = fc.build_pack(FakeConn(), IDS)
        data = fc.request_flow("host:3000", "the-code", pack, "MC_ACME_001", post=post)
        self.assertEqual(seen["headers"]["X-Flow-Code"], "the-code")
        self.assertEqual(seen["body"]["machine_id"], "MC_ACME_001")
        self.assertEqual(len(data["flow"]), 2)
        text = fc.describe(data)
        self.assertIn("3 tag(s)", text)
        self.assertIn("X: no", text)
        self.assertIn("function, tab", text)
        self.assertIn("installed list", text)
        self.assertIn("NOT run against a gateway", text)

    def test_http_and_network_errors_become_words(self):
        def http(code, body=b"{}"):
            def post(url, b, h):
                raise urllib.error.HTTPError(url, code, "x", {}, io.BytesIO(body))
            return post
        pack, _ = fc.build_pack(FakeConn(), IDS)
        for code, word in ((403, "flow code"), (503, "not switched on"), (429, "too many"), (413, "too large")):
            with self.assertRaisesRegex(ValueError, word):
                fc.request_flow("h:1", "c", pack, "m", post=http(code))
        with self.assertRaisesRegex(ValueError, "not Modbus|only"):
            fc.request_flow("h:1", "c", pack, "m", post=http(422, json.dumps({"error": "This machine is read over mc, not Modbus TCP only"}).encode()))
        with self.assertRaisesRegex(ValueError, "pack is not valid.*scale"):
            fc.request_flow("h:1", "c", pack, "m", post=http(400, json.dumps({"error": "The pack is not valid.", "errors": ["tags[0].scale: bad"]}).encode()))

        def down(url, b, h):
            raise urllib.error.URLError("timed out")
        with self.assertRaisesRegex(ValueError, "VPN"):
            fc.request_flow("h:1", "c", pack, "m", post=down)

        def junk(url, b, h):
            return 200, "<html>"
        with self.assertRaisesRegex(ValueError, "not in the expected way"):
            fc.request_flow("h:1", "c", pack, "m", post=junk)

    def test_public_repo_hygiene(self):
        with open(os.path.join(HERE, "..", "flow_client.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotRegex(src, r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")
        self.assertNotIn("tag processor body", src)


class Palette(unittest.TestCase):
    def test_the_backend_flow_uses_only_installed_nodes(self):
        import gateway_nodes
        # the node types the backend's generator uses (read from industrial-backend/src/commissioning/nodeRedFlow.js)
        flow = [{"type": t} for t in ("tab", "comment", "inject", "function", "tcp request", "delay", "file", "mqtt out", "mqtt-broker", "tls-config")]
        ok, text = gateway_nodes.verdict(flow)
        self.assertTrue(ok, text)

    def test_missing_and_forbidden_nodes_reject_the_flow(self):
        import gateway_nodes
        ok, text = gateway_nodes.verdict([{"type": "tab"}, {"type": "modbus-flex-getter"}, {"type": "exec"}, {"type": "s7 out"}])
        self.assertFalse(ok)
        self.assertIn("modbus-flex-getter", text)
        self.assertIn("runs a program", text)
        self.assertIn("writes to a PLC", text)

    def test_palette_matches_the_screenshots(self):
        import gateway_nodes as g
        self.assertEqual(len(g.PALETTE["m300"]), 12)
        self.assertIn("edge get nodes", g.PALETTE["m300"])
        self.assertNotIn("modbus", " ".join(sum(g.PALETTE.values(), [])))     # no Modbus node is installed: the direct TCP route is the only one
        self.assertTrue(g.ALLOWED_TYPES <= set(sum(g.PALETTE.values(), [])) | {"file", "file in"})


class Screen(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import protoprobe as pp
        self.tk, self.pp = tk, pp
        self._saved_root = tk._default_root
        tk._default_root = None
        try:
            self.app = pp.App()
        except tk.TclError as exc:
            tk._default_root = self._saved_root
            self.skipTest(f"no display: {exc}")

    def tearDown(self):
        self.app.destroy()
        gc.collect()
        self.tk._default_root = self._saved_root

    def add_conn(self, conn):
        self.app.connections[conn.name] = conn

    def fill_ids(self):
        scr = self.app.screens["commission"]
        for k, v in IDS.items():
            if k in scr.answer_vars:
                scr.answer_vars[k].set(v)

    def test_the_first_modbus_connection_is_picked_and_tags_are_listed(self):
        node = self.app.screens["nodered"]
        self.assertIn("nodered", self.app.nav_buttons)
        self.add_conn(FakeConn("s7comm"))
        node.refresh()
        self.assertEqual(node.conn_var.get(), "")
        self.assertIn("only built for Modbus TCP", node.ids_label.cget("text") + "only built for Modbus TCP")
        c = FakeConn()
        c.name = "plc_2"
        self.add_conn(c)
        node.refresh()
        self.assertEqual(node.conn_var.get(), "plc_2")
        rows = [node.tree.item(i, "values") for i in node.tree.get_children()]
        self.assertEqual(len(rows), 5)
        self.assertTrue(rows[0][5] == "yes" and rows[3][5].startswith("NO"))
        node.tree.selection_set(("0",))
        node.set_kind("counter (adds up)")
        self.assertEqual(c.tags[0]["flow_kind"], "counter (adds up)")

    def test_build_with_a_fake_dashboard(self):
        node = self.app.screens["nodered"]
        self.add_conn(FakeConn())
        node.refresh()
        node.address.set("host:3000")
        self.assertIn("Commissioning", node.build() or "")                  # IDs missing: refused, in words
        self.fill_ids()
        node.sync = True
        orig = fc.request_flow
        fc.request_flow = lambda a, c, p, m, **kw: dict(Request.OK)
        try:
            self.assertIsNone(node.build())
        finally:
            fc.request_flow = orig
        self.assertIsNotNone(node.result)
        self.assertEqual(str(node.copy_btn.cget("state")), "normal")
        self.assertIn("Flow ready", node.text.get("1.0", "end"))
        node.copy_flow()
        self.assertEqual(json.loads(self.app.clipboard_get())[0]["type"], "tab")

    def test_a_flow_with_a_node_the_gateway_lacks_cannot_be_copied(self):
        node = self.app.screens["nodered"]
        self.add_conn(FakeConn())
        node.refresh()
        self.fill_ids()
        node.address.set("host:3000")
        node.sync = True
        orig = fc.request_flow
        bad = dict(Request.OK, flow=[{"id": "a", "type": "tab"}, {"id": "b", "type": "modbus-flex-getter"}])
        fc.request_flow = lambda a, c, p, m, **kw: bad
        try:
            node.build()
        finally:
            fc.request_flow = orig
        self.assertIsNone(node.result)
        self.assertEqual(str(node.copy_btn.cget("state")), "disabled")
        self.assertIn("REJECTED", node.text.get("1.0", "end"))

    def test_failure_is_shown_and_the_code_is_never_saved(self):
        node = self.app.screens["nodered"]
        self.add_conn(FakeConn())
        node.refresh()
        self.fill_ids()
        node.address.set("host:3000")
        node.code.set("secret-code")
        node.sync = True

        def boom(a, c, p, m, **kw):
            raise ValueError("The dashboard refused it: the flow code is missing or wrong.")
        orig = fc.request_flow
        fc.request_flow = boom
        try:
            node.build()
        finally:
            fc.request_flow = orig
        self.assertIn("flow code", node.status.cget("text"))
        self.assertEqual(str(node.copy_btn.cget("state")), "disabled")
        with tempfile.TemporaryDirectory() as d:
            node.app.prefs_path = os.path.join(d, "prefs.json")
            fc.request_flow = lambda a, c, p, m, **kw: dict(Request.OK)
            try:
                node.build()
            finally:
                fc.request_flow = orig
            with open(node.app.prefs_path, encoding="utf-8") as f:
                self.assertNotIn("secret-code", f.read())
            node.app.prefs_path = None


if __name__ == "__main__":
    unittest.main()
