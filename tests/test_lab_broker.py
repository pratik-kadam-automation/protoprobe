"""The built-in lab MQTT broker, tested with real sockets and the real paho client (loopback only)."""
import socket
import threading
import time
import unittest

import lab_broker as lb


class Matching(unittest.TestCase):
    def test_filters(self):
        yes = [("a/b", "a/b"), ("a/+", "a/b"), ("a/#", "a/b/c"), ("#", "x/y"), ("a/#", "a"), ("+/b", "a/b")]
        no = [("a/+", "a/b/c"), ("a/b", "a/c"), ("+", "a/b"), ("#", "$SYS/x"), ("a/b/c", "a/b")]
        for f, t in yes:
            self.assertTrue(lb.topic_matches(f, t), (f, t))
        for f, t in no:
            self.assertFalse(lb.topic_matches(f, t), (f, t))

    def test_only_this_laptop(self):
        with self.assertRaises(ValueError):
            lb.LabBroker(host="0.0.0.0")


class WithPaho(unittest.TestCase):
    def setUp(self):
        self.b = lb.LabBroker(port=0)
        self.port = self.b.start()
        self.addCleanup(self.b.stop)

    def client(self, cid, qos_sub=0):
        import paho.mqtt.client as mqtt
        got, ready = [], threading.Event()
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid, protocol=mqtt.MQTTv311)
        c.on_connect = lambda cl, u, f, rc, p=None: ready.set()
        c.on_message = lambda cl, u, m: got.append((m.topic, m.payload.decode()))
        c.connect("127.0.0.1", self.port, 30)
        c.loop_start()
        self.addCleanup(lambda: (c.loop_stop(), c.disconnect()))
        self.assertTrue(ready.wait(3), "connect")
        return c, got

    def wait(self, got, n=1, secs=3):
        end = time.time() + secs
        while len(got) < n and time.time() < end:
            time.sleep(0.02)

    def test_publish_reaches_a_subscriber_at_each_qos(self):
        sub, got = self.client("sub")
        sub.subscribe("protoprobe-lab/#")
        time.sleep(0.3)
        pub, _ = self.client("pub")
        for q in (0, 1, 2):
            pub.publish("protoprobe-lab/q%d" % q, "m%d" % q, qos=q).wait_for_publish(3)
        self.wait(got, 3)
        self.assertEqual(sorted(got), [("protoprobe-lab/q0", "m0"), ("protoprobe-lab/q1", "m1"), ("protoprobe-lab/q2", "m2")])

    def test_unsubscribed_topics_are_not_delivered_and_unsubscribe_works(self):
        sub, got = self.client("s2")
        sub.subscribe("a/b")
        time.sleep(0.3)
        pub, _ = self.client("p2")
        pub.publish("a/c", "no").wait_for_publish(3)
        pub.publish("a/b", "yes").wait_for_publish(3)
        self.wait(got)
        sub.unsubscribe("a/b")
        time.sleep(0.3)
        pub.publish("a/b", "after").wait_for_publish(3)
        time.sleep(0.4)
        self.assertEqual(got, [("a/b", "yes")])

    def test_retained_message_goes_to_a_later_subscriber(self):
        pub, _ = self.client("p3")
        pub.publish("r/t", "kept", retain=True).wait_for_publish(3)
        time.sleep(0.2)
        sub, got = self.client("s3")
        sub.subscribe("r/#")
        self.wait(got)
        self.assertEqual(got, [("r/t", "kept")])

    def test_mqtt5_client_is_refused_in_words_not_hung(self):
        s = socket.create_connection(("127.0.0.1", self.port), 2)
        s.settimeout(2)
        body = b"\x00\x04MQTT" + bytes([5, 2, 0, 60]) + b"\x00" + b"\x00\x01x"
        s.sendall(bytes([0x10, len(body)]) + body)
        self.assertEqual(s.recv(4), bytes([0x20, 2, 0, 1]))
        s.close()

    def test_stop_closes_the_port(self):
        self.b.stop()
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", self.port), 0.5)


if __name__ == "__main__":
    unittest.main()
