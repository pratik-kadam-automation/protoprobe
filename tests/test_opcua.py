import tempfile
import time
import unittest

import opcua_client
import opcua_screen
import opcua_sim

try:
    import tkinter as tk
    _r = tk.Tk()
    _r.destroy()
    HAVE_TK = True
except Exception:
    HAVE_TK = False


class Client(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = opcua_sim.Simulator(port=48471)
        cls.sim.start()

    @classmethod
    def tearDownClass(cls):
        cls.sim.stop()

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.session = opcua_client.Session(self.folder.name)
        self.addCleanup(self.session.shutdown)

    def test_secure_connect_browse_and_watch(self):
        rows = self.session.endpoints(self.sim.url)
        self.assertEqual(rows[0]["mode"], "SignAndEncrypt")
        self.assertEqual(rows[-1]["label"], "No security")
        self.session.connect(self.sim.url, rows[0], opcua_sim.USER, opcua_sim.PASSWORD)
        machine = next(n for n in self.session.browse() if n["name"] == "Demo_Caster")
        speed = self.session.browse(machine["node_id"])[0]
        self.session.watch(speed["node_id"])
        for _ in range(40):
            if speed["node_id"] in self.session.values:
                break
            time.sleep(0.1)
        self.assertEqual(self.session.values[speed["node_id"]][1], "Good")
        self.assertEqual(dict(self.session.details(speed["node_id"]))["Server says you may write it"], "no")

    def test_a_wrong_password_is_said_in_plain_words(self):
        rows = self.session.endpoints(self.sim.url)
        with self.assertRaisesRegex(opcua_client.OpcError, "refused this user name"):
            self.session.connect(self.sim.url, rows[0], opcua_sim.USER, "wrong")
        self.assertFalse(self.session.connected)

    def test_there_is_no_way_to_write(self):
        self.assertEqual([n for n in dir(self.session) if "write" in n.lower() or "call" in n.lower()], [])


@unittest.skipUnless(HAVE_TK, "no display")
class Screen(unittest.TestCase):
    def test_practice_server_to_connections(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        added = []
        screen = opcua_screen.OpcUaScreen(root, None, folder.name, add_tags=lambda url, tags: added.append((url, tags)) or ("opc", len(tags)),
                                          confirm=lambda *_: True)
        self.addCleanup(screen.shutdown)

        def wait(done):
            for _ in range(300):
                root.update()
                screen.pump()
                if done():
                    return
                time.sleep(0.05)
            self.fail(screen.status.cget("text"))

        screen.toggle_practice()
        wait(lambda: screen.sim is not None)
        screen.find_endpoints()
        wait(lambda: screen.rows)
        screen.connect()
        wait(lambda: screen.tree.get_children())
        machine = next(i for i, n in screen.nodes.items() if n["name"] == "Demo_Caster")
        screen.open_node(machine)
        wait(lambda: len(screen.tree.get_children(machine)) == 5)
        first = screen.nodes[screen.tree.get_children(machine)[0]]
        screen.watch_node(first["node_id"], first["name"])
        wait(lambda: screen.watch.get_children() and screen.watch.item(first["node_id"], "values") and screen.watch.item(first["node_id"], "values")[1] == "Good")
        screen.add_to_connections()
        self.assertEqual([t["name"] for t in added[0][1]], ["Speed"])

        screen.sim.stop()                                   # the server dies: old values must not look good
        wait(lambda: screen.watch.item(first["node_id"], "values")[1] == "OLD")
        self.assertIn("lost", screen.status.cget("text"))

        screen.url.set("opc.tcp://127.0.0.1:1")             # another address: the endpoints of the first one are forgotten
        screen.connect()
        self.assertIn("Find endpoints first", screen.status.cget("text"))

    def test_clicks_made_while_busy_are_kept_and_a_disconnect_drops_old_answers(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        screen = opcua_screen.OpcUaScreen(root, None, folder.name)
        self.addCleanup(screen.shutdown)
        got = []
        screen._do("a", lambda: time.sleep(0.2) or 1, got.append)
        screen._do("b", lambda: 2, got.append)
        for _ in range(40):
            screen.pump()
            time.sleep(0.02)
        self.assertEqual(got, [1, 2])
        screen._do("old", lambda: time.sleep(0.2) or 3, got.append)
        screen.disconnect()
        for _ in range(40):
            screen.pump()
            time.sleep(0.02)
        self.assertEqual(got, [1, 2])
        self.assertEqual(screen.status.cget("text"), "Not connected.")


if __name__ == "__main__":
    unittest.main()
