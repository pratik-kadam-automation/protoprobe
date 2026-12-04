"""The Wireshark-style parts of Capture: named adapters (Wi-Fi / Ethernet / VPN), port labels, 'who talked to whom', and capturing every host (fake socket, no network)."""
import os
import socket
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import capture  # noqa: E402
import netcheck  # noqa: E402

WIN = """Windows IP Configuration

Wireless LAN adapter Wi-Fi:

   Connection-specific DNS Suffix  . :
   IPv4 Address. . . . . . . . . . . : 10.0.0.104
   Subnet Mask . . . . . . . . . . . : 255.255.255.0
   Default Gateway . . . . . . . . . : 10.0.0.1

Ethernet adapter vEthernet (WSL (Hyper-V firewall)):

   IPv4 Address. . . . . . . . . . . : 172.20.64.1
   Subnet Mask . . . . . . . . . . . : 255.255.240.0

Ethernet adapter OpenVPN Connect DCO Adapter:

   Media State . . . . . . . . . . . : Media disconnected
"""
LIN = "2: eth0    inet 10.1.2.3/24 brd 10.1.2.255 scope global eth0\\       valid_lft forever\n3: wlp2s0    inet 192.168.1.7/24 brd 192.168.1.255 scope global wlp2s0\n1: lo    inet 127.0.0.1/8 scope host lo\n"


def pkt(src, dst, proto, sport, dport, payload=b""):
    if proto == 17:
        body = struct.pack("!HHHH", sport, dport, 8 + len(payload), 0) + payload
    else:
        body = struct.pack("!HHIIBBHHH", sport, dport, 0, 0, 5 << 4, 0x18, 0, 0, 0) + payload
    head = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(body), 0, 0, 64, proto, 0, socket.inet_aton(src), socket.inet_aton(dst))
    return head + body


class Adapters(unittest.TestCase):
    def test_windows_names_and_kinds(self):
        rows = netcheck.parse_ipconfig_named(WIN)
        by = {r["name"]: r for r in rows}
        self.assertEqual(by["Wi-Fi"]["ip"], "10.0.0.104")
        self.assertEqual(by["Wi-Fi"]["kind"], "Wi-Fi")
        self.assertEqual(by["vEthernet (WSL (Hyper-V firewall)):"[:-1]]["kind"], "Virtual")
        self.assertNotIn("OpenVPN Connect DCO Adapter", by)                   # no address: not listed

    def test_windows_hidden_and_virtual_adapter_names(self):
        kind = netcheck._adapter_kind
        self.assertEqual(kind("Local Area Connection* 10"), "Virtual")
        self.assertEqual(kind("vEthernet (WSL (Hyper-V firewall))"), "Virtual")
        self.assertEqual(kind("OpenVPN Connect DCO Adapter"), "VPN")
        self.assertEqual(kind("Bluetooth Network Connection"), "Virtual")
        self.assertEqual(kind("Local Area Connection"), "Ethernet")
        self.assertEqual(kind("Wi-Fi"), "Wi-Fi")

    def test_description_decides_when_the_name_says_nothing(self):
        text = """Ethernet adapter Local Area Connection:

   Description . . . . . . . . . . . : TAP-Windows Adapter V9 for OpenVPN Connect
   IPv4 Address. . . . . . . . . . . : 10.8.0.6
   Subnet Mask . . . . . . . . . . . : 255.255.255.0

Ethernet adapter Ethernet:

   Description . . . . . . . . . . . : Intel(R) Ethernet Connection (4) I219-V
   IPv4 Address. . . . . . . . . . . : 10.0.0.50
   Subnet Mask . . . . . . . . . . . : 255.255.255.0

Wireless LAN adapter Local Area Connection* 10:

   Description . . . . . . . . . . . : Microsoft Wi-Fi Direct Virtual Adapter
   IPv4 Address. . . . . . . . . . . : 10.0.0.77
   Subnet Mask . . . . . . . . . . . : 255.255.255.0
"""
        by = {r["name"]: r["kind"] for r in netcheck.parse_ipconfig_named(text)}
        self.assertEqual(by["Local Area Connection"], "VPN")
        self.assertEqual(by["Ethernet"], "Ethernet")
        self.assertEqual(by["Local Area Connection* 10"], "Virtual")
        self.assertEqual(netcheck._adapter_kind("Local Area Connection"), "Ethernet")   # no description known: by name

    def test_linux_names(self):
        rows = netcheck.parse_ip_addr_named(LIN)
        self.assertEqual([(r["name"], r["ip"], r["kind"]) for r in rows], [("eth0", "10.1.2.3", "Ethernet"), ("wlp2s0", "192.168.1.7", "Wi-Fi")])


class Labels(unittest.TestCase):
    def test_ports_and_conversations(self):
        dns = capture.parse_ipv4(pkt("10.0.0.104", "8.8.8.8", 17, 50000, 53, b"x" * 20))
        tls = capture.parse_ipv4(pkt("10.0.0.104", "1.2.3.4", 6, 50001, 443, b"y" * 30))
        mb = capture.parse_ipv4(pkt("10.0.0.31", "10.0.0.104", 6, 502, 50002, bytes.fromhex("000100000006010300000002")))
        self.assertEqual(capture.label_for(dns), "DNS")
        self.assertEqual(capture.label_for(tls), "TLS")
        self.assertEqual(capture.label_for(mb), "Modbus")
        lines = capture.conversations([dns, dns, tls, mb], "10.0.0.104")
        self.assertTrue(lines[0].startswith("8.8.8.8") and "DNS" in lines[0] and "2 packet(s)" in lines[0])
        self.assertIn("Npcap", "\n".join(lines))
        self.assertIn("No packet was seen", capture.conversations([], "1.1.1.1")[0])


class AnyHost(unittest.TestCase):
    def test_keeps_everything_or_only_the_plc(self):
        a = pkt("10.0.0.5", "10.0.0.9", 17, 1, 2)
        b = pkt("10.0.0.5", "10.0.0.77", 17, 1, 2)

        def run(**kw):
            cap = capture.Capture(**kw)
            data = [a, b]

            class Sock:
                def recv(self, n):
                    if data:
                        return data.pop(0)
                    cap._stop.set()
                    raise OSError

            cap._sock, cap._ethernet = Sock(), False
            cap._loop()
            return cap.packets
        self.assertEqual(len(run(any_host=True)), 2)
        self.assertEqual(len(run(plc_ip="10.0.0.9")), 1)


if __name__ == "__main__":
    unittest.main()


class Health(unittest.TestCase):
    def tcp(self, src, dst, sport, dport, flags, seq, payload=b"", win=1000, ts=0.0):
        body = struct.pack("!HHIIBBHHH", sport, dport, seq, 0, 5 << 4, flags, win, 0, 0) + payload
        head = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(body), 0, 0, 64, 6, 0, socket.inet_aton(src), socket.inet_aton(dst))
        return capture.parse_ipv4(head + body, ts=ts)

    def test_retransmission_reset_setup_and_reply_time(self):
        me, plc = "10.0.0.2", "10.0.0.9"
        pk = [self.tcp(me, plc, 5000, 102, 0x02, 100, ts=0.0), self.tcp(plc, me, 102, 5000, 0x12, 900, ts=0.020),
              self.tcp(me, plc, 5000, 102, 0x18, 101, b"req", ts=1.0), self.tcp(me, plc, 5000, 102, 0x18, 101, b"req", ts=1.3),      # sent again
              self.tcp(plc, me, 102, 5000, 0x18, 901, b"rep", ts=1.35), self.tcp(plc, me, 102, 5000, 0x04, 904, ts=2.0)]
        text = "\n".join(capture.tcp_health(pk))
        self.assertIn("1 packet(s) were sent again", text)
        self.assertIn("1 reset", text)
        self.assertIn("20 ms", text)
        n, avg, worst = capture.reply_times(pk, me)
        self.assertEqual(n, 1)
        self.assertAlmostEqual(avg, 50, delta=1)                 # the later request (1.3 s) paired with the reply at 1.35 s
        self.assertIsNone(capture.reply_times([pk[0]], me))

    def test_filter_and_hexdump(self):
        p = capture.parse_ipv4(pkt("10.0.0.2", "10.0.0.9", 6, 5000, 502, bytes.fromhex("000100000006010300000002")))
        self.assertTrue(capture.matches_filter(p, "modbus"))
        self.assertTrue(capture.matches_filter(p, "port 502 10.0.0.9"))
        self.assertFalse(capture.matches_filter(p, "s7"))
        self.assertTrue(capture.matches_filter(p, ""))
        d = capture.hexdump(b"ABC\x00")
        self.assertTrue(d.startswith("0000  41 42 43 00") and d.endswith("ABC."))


class Files(unittest.TestCase):
    def packets(self):
        return [capture.parse_ipv4(pkt("10.0.0.2", "10.0.0.9", 17, 5000, 5006, b"req"), ts=100.0),
                capture.parse_ipv4(pkt("10.0.0.9", "10.0.0.2", 17, 5006, 5000, b"rep"), ts=100.25)]

    def test_own_pcap_round_trip(self):
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "c.pcap")
        capture.write_pcap(path, self.packets())
        got, skipped, err = capture.load_capture(path)
        self.assertEqual((len(got), skipped, err), (2, 0, ""))
        self.assertAlmostEqual(got[1]["ts"], 100.25, places=3)
        self.assertEqual(capture.guess_local_ip(got, "10.0.0.9"), "10.0.0.2")
        self.assertIsNone(capture.guess_local_ip(got, "10.9.9.9"))

    def test_pcapng_ethernet_with_arp_skipped(self):
        def block(btype, body):
            body += b"\x00" * (-len(body) % 4)
            return struct.pack("<II", btype, len(body) + 12) + body + struct.pack("<I", len(body) + 12)
        eth = b"\xaa" * 6 + b"\xbb" * 6 + b"\x08\x00"
        arp = b"\xaa" * 6 + b"\xbb" * 6 + b"\x08\x06" + b"\x00" * 28
        shb = block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
        idb = block(1, struct.pack("<HHI", 1, 0, 65535))                     # Ethernet, default microseconds
        ts = 100_250_000                                                     # microseconds
        def epb(frame):
            return block(6, struct.pack("<IIIII", 0, ts >> 32, ts & 0xFFFFFFFF, len(frame), len(frame)) + frame)
        data = shb + idb + epb(eth + pkt("10.0.0.2", "10.0.0.9", 17, 5000, 5006, b"x")) + epb(arp)
        got, skipped, err = capture.read_pcap_bytes(data)
        self.assertEqual((len(got), skipped, err), (1, 1, ""))
        self.assertAlmostEqual(got[0]["ts"], 100.25, places=3)
        self.assertEqual(got[0]["dst"], "10.0.0.9")

    def test_unknown_files_say_so(self):
        self.assertIn("not a pcap", capture.read_pcap_bytes(b"x" * 40)[2])
        self.assertIn("too short", capture.read_pcap_bytes(b"x")[2])
        self.assertIn("link type", capture.read_pcap_bytes(b"\xd4\xc3\xb2\xa1" + b"\x00" * 16 + struct.pack("<I", 105))[2])
