"""The MQTT viewer: real sockets against the built-in broker (loopback), and the window."""
import gc
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import lab_broker
import lab_mqtt_view as view

try:
    import paho.mqtt.client as mqtt
except ImportError:
    mqtt = None


class Pretty(unittest.TestCase):
    def test_json_text_and_bytes(self):
        self.assertEqual(view.pretty(b'{"a":1}'), '{\n  "a": 1\n}')
        self.assertEqual(view.pretty(b"hello"), "hello")
        self.assertIn("ff 00", view.pretty(b"\xff\x00"))
        self.assertIn("cut:", view.pretty(b"x" * (view.MAX_SHOWN + 1)))


class Settings(unittest.TestCase):
    def test_mistakes_are_said_in_words(self):
        li = view.Listener(client_factory=lambda cid: self.fail("no client for bad settings"))
        self.assertIn("port", li.connect("127.0.0.1", "abc", "a/#"))
        self.assertIn("topic", li.connect("127.0.0.1", "1883", " , "))
        self.assertIn("not there", li.connect("127.0.0.1", "1883", "a/#", ca="no-such-file.pem"))

    def test_it_cannot_publish(self):
        with open(view.__file__, encoding="utf-8") as f:
            self.assertNotIn(".publish(", f.read())


@unittest.skipIf(mqtt is None, "paho-mqtt not installed")
class Live(unittest.TestCase):
    def test_a_long_message_arrives_whole(self):
        broker = lab_broker.LabBroker(0)
        broker.start()
        self.addCleanup(broker.stop)
        li = view.Listener()
        self.addCleanup(li.disconnect)
        self.assertIsNone(li.connect("127.0.0.1", broker.port, "t/#, other/x"))
        kind, text, ok = li.events.get(timeout=5)
        self.assertTrue(ok, text)
        time.sleep(0.3)
        api = getattr(mqtt, "CallbackAPIVersion", None)
        pub = mqtt.Client(api.VERSION2, client_id="t-pub") if api else mqtt.Client(client_id="t-pub")
        pub.connect("127.0.0.1", broker.port, 30)
        pub.loop_start()
        self.addCleanup(pub.loop_stop)
        body = b'{"k":"' + b"y" * 5000 + b'"}'
        pub.publish("t/one", body).wait_for_publish(5)
        event = li.events.get(timeout=5)
        self.assertEqual(event[2:4], ("t/one", body))


class Window(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.root.withdraw()
        self.addCleanup(gc.collect)
        self.addCleanup(self.root.destroy)

    def test_each_topic_can_be_inspected_alone(self):
        v = view.MqttViewer(self.root, listener=view.Listener(client_factory=lambda cid: None))
        v.listener.events.put(("message", time.time(), "plant/quiet", b'{"q":1}', 0, False))
        for n in range(view.MAX_MESSAGES + 50):
            v.listener.events.put(("message", time.time(), "plant/busy", b'{"n":%d}' % n, 0, False))
        for _ in range(4):
            v.drain()
        self.assertEqual([v.topic_list.item(r, "text") for r in v.topic_list.get_children()], ["all topics", "plant/quiet", "plant/busy"])
        v.topic_list.selection_set(v.topics["plant/quiet"][0])
        v.pick_topic()
        self.assertEqual(len(v.table.get_children()), 1)
        self.assertIn('"q": 1', v.text.get("1.0", "end"))
        v.listener.events.put(("message", time.time(), "plant/busy", b"2", 0, False))
        v.drain()
        self.assertEqual(len(v.table.get_children()), 1)          # the other topic does not intrude
        v.topic_list.selection_set("all")
        v.pick_topic()
        self.assertEqual(len(v.table.get_children()), view.MAX_MESSAGES)
        v.close()

    def test_messages_are_listed_filtered_and_shown_in_full(self):
        v = view.MqttViewer(self.root, listener=view.Listener(client_factory=lambda cid: None))
        for n, topic in enumerate(("a/data", "b/data")):
            v.listener.events.put(("message", time.time(), topic, b'{"n":%d}' % n, 0, False))
        v.drain()
        self.assertEqual(len(v.table.get_children()), 2)
        v.show()
        self.assertIn('"n": 1', v.text.get("1.0", "end"))
        v.vars["find"].set("A/")
        self.assertEqual(len(v.table.get_children()), 1)
        for _ in range(view.MAX_MESSAGES + 20):
            v.listener.events.put(("message", time.time(), "a/x", b"1", 0, False))
        for _ in range(3):
            v.drain()
        self.assertEqual(len(v.messages), view.MAX_MESSAGES)
        v.clear()
        self.assertEqual(v.table.get_children(), ())
        v.close()


if __name__ == "__main__":
    unittest.main()
