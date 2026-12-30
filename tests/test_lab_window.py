"""The Lab window: which tabs a flow gives, and the little server (loopback only)."""
import json
import os
import sys
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import lab_window as lw

FLOW = [
    {"id": "off", "type": "tab", "disabled": True},
    {"id": "c", "type": "function", "name": "CONFIG (edit me)", "func": "var site = {\n  // http: 'old',\n  deployment_id: 'DP_SITEB_001'};"},
    {"id": "1", "type": "http in", "method": "get", "url": "/:s/data"},
    {"id": "2", "type": "http in", "method": "get", "url": "/:s/view"},
    {"id": "3", "type": "http in", "method": "get", "url": "my page"},
    {"id": "4", "type": "http in", "method": "post", "url": "/write"},
    {"id": "5", "type": "http in", "method": "get", "url": "/item/:id"},
    {"id": "6", "type": "http in", "method": "get", "url": "/hidden", "z": "off"},
]


class Tabs(unittest.TestCase):
    def test_editor_first_then_the_get_pages_view_before_the_rest(self):
        found, note = lw.pages(FLOW, "http://127.0.0.1:1880")
        self.assertEqual([p["title"] for p in found], ["Editor", "/siteb/view", "/my page", "/siteb/data"])
        self.assertEqual(found[2]["url"], "http://127.0.0.1:1880/my%20page")
        self.assertIn("/item/:id", note)

    def test_the_web_name_follows_config(self):
        self.assertEqual(lw.web_name([{"type": "function", "name": "CONFIG", "func": "var site = {http: 'demo2', deployment_id: 'DP_X_1'};"}]), "demo2")
        self.assertEqual(lw.web_name([]), "")


class Server(unittest.TestCase):
    def test_it_serves_the_tab_page_and_the_list_and_nothing_else(self):
        w = lw.LabWindow(fetch=lambda base: FLOW)
        url = w.start()
        self.addCleanup(w.stop)
        self.assertEqual(w.start(), url)
        self.assertTrue(url.startswith("http://127.0.0.1:"))
        with urllib.request.urlopen(url, timeout=5) as r:
            self.assertIn(b"Reload tab", r.read())
        with urllib.request.urlopen(url + "pages", timeout=5) as r:
            self.assertEqual(json.load(r)["pages"][0]["title"], "Editor")
        for request in (url + "flows", urllib.request.Request(url, headers={"Host": "evil.example"})):
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(request, timeout=5)

    def test_node_red_not_running_is_said(self):
        def refused(base):
            raise OSError("refused")
        self.assertIn("not answering", lw.LabWindow(fetch=refused).listing()["note"])


if __name__ == "__main__":
    unittest.main()
