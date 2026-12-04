"""How much mobile data an MQTT output will use, worked out from the JSON the engineer configured.

Pure arithmetic, no network, no Tk. Direction is the gateway's: UP = what it sends (the JSON), DOWN = what it receives (acknowledgements).
It adds up, per message: the MQTT PUBLISH packet (fixed header, topic, packet id for QoS 1/2, the JSON), the QoS acknowledgements, TCP/IP headers,
the TLS record overhead, and (optionally) the VPN tunnel's overhead on every packet; plus keep-alive pings when the output is idle longer than the
keep-alive, and a handshake for every reconnect. It is an ESTIMATE (about plus or minus 20 percent): real traffic also depends on retransmissions, delayed ACKs and
the radio link. The dashboard's Data usage page shows the measured figure; compare them after a week and trust the measured one.
"""
import math

TCP_IP = 40                      # IPv4 (20) + TCP (20) header on every segment
TLS_OVERHEAD = {"1.3": 22, "1.2": 29, "1.1": 50, "1.0": 50, "auto": 29}   # per TLS record: header + nonce/IV + tag/MAC (+ padding for the CBC versions)
HANDSHAKE_TLS = (2000, 4500)     # up, down: a TLS connect with certificates (mutual TLS), rough
HANDSHAKE_PLAIN = (100, 60)      # MQTT CONNECT / CONNACK without TLS, rough
DEFAULT_VPN_OVERHEAD = 60        # outer IP + UDP header and the OpenVPN header and tag, per packet
SECONDS_PER_DAY = 86400


def remaining_length_bytes(n):
    """Bytes the MQTT 'remaining length' field takes for a packet body of n bytes."""
    return 1 if n < 128 else 2 if n < 16384 else 3 if n < 2097152 else 4


def publish_packet_bytes(topic, payload_bytes, qos):
    """Size of one MQTT 3.1.1 PUBLISH packet on the wire (before TCP/TLS)."""
    body = 2 + len(topic.encode("utf-8")) + (2 if qos else 0) + payload_bytes
    return 1 + remaining_length_bytes(body) + body


def estimate(payload_bytes, topic, interval_s, qos=1, keepalive_s=30, tls=True, tls_version="auto", vpn=True,
             vpn_overhead=DEFAULT_VPN_OVERHEAD, reconnects_per_day=0, margin_pct=10, days_in_month=30):
    """Returns a dict: per_message / per_day / per_month each with up, down, total (bytes), plus the packet size, counts and the assumptions used."""
    if payload_bytes <= 0:
        raise ValueError("the JSON is empty")
    if interval_s <= 0:
        raise ValueError("the send interval must be above 0 seconds")
    if qos not in (0, 1, 2):
        raise ValueError("QoS must be 0, 1 or 2")
    payload = payload_bytes * (1 + margin_pct / 100.0)
    tls_over = TLS_OVERHEAD.get(tls_version, 29) if tls else 0
    per_packet = TCP_IP + (vpn_overhead if vpn else 0)
    mss = (1360 if vpn else 1460) - 0

    def wire(mqtt_bytes):
        """One MQTT packet carried as one TLS record in as many TCP segments as needed: bytes on the link."""
        data = mqtt_bytes + tls_over
        return data + max(1, math.ceil(data / mss)) * per_packet

    ack = per_packet                                    # a TCP acknowledgement with no data
    pub = publish_packet_bytes(topic, int(round(payload)), qos)
    if qos == 0:
        up, down = wire(pub), ack
    elif qos == 1:
        up, down = wire(pub) + ack, wire(4)             # PUBACK carries the TCP ack; the gateway then acknowledges it
    else:
        up, down = wire(pub) + wire(4) + ack, wire(4) + wire(4)   # PUBLISH, PUBREL | PUBREC, PUBCOMP

    messages_per_day = SECONDS_PER_DAY / float(interval_s)
    day_up, day_down = up * messages_per_day, down * messages_per_day

    pings_per_day = 0.0
    if keepalive_s and interval_s > keepalive_s:        # a ping only when nothing was sent for a whole keep-alive
        pings_per_day = max(0.0, SECONDS_PER_DAY / float(keepalive_s) - messages_per_day)
        day_up += pings_per_day * (wire(2) + ack)
        day_down += pings_per_day * wire(2)

    hs_up, hs_down = HANDSHAKE_TLS if tls else HANDSHAKE_PLAIN
    day_up += reconnects_per_day * hs_up
    day_down += reconnects_per_day * hs_down

    def block(u, d):
        return {"up": int(round(u)), "down": int(round(d)), "total": int(round(u + d))}

    assumptions = [
        f"JSON of {payload_bytes} bytes plus a {margin_pct:g}% margin (a value can print longer than the sample).",
        f"MQTT 3.1.1 PUBLISH of {pub} bytes at QoS {qos}; topic {len(topic.encode('utf-8'))} bytes.",
        f"TLS {'on, record overhead %d bytes' % tls_over if tls else 'off (plain MQTT)'}.",
        f"TCP/IP headers of {TCP_IP} bytes on every packet, one TCP segment holds up to {mss} bytes.",
        (f"VPN tunnel adds {vpn_overhead} bytes to every packet." if vpn else "No VPN tunnel counted."),
        f"One message every {interval_s:g} s = {messages_per_day:,.0f} a day.",
        (f"Keep-alive pings: about {pings_per_day:,.0f} a day (the output is idle longer than {keepalive_s} s)." if pings_per_day else "No keep-alive pings (messages are sent more often than the keep-alive)."),
        f"{reconnects_per_day:g} reconnect(s) a day at about {hs_up + hs_down} bytes each.",
        "Not counted: retransmissions after packet loss, delayed ACK savings, DNS, time sync, other traffic of the gateway (web page, Node-RED).",
        "Accuracy about plus or minus 20%. The dashboard's Data usage page shows the measured figure: trust that one after a week.",
    ]
    return {"payload_bytes": payload_bytes, "publish_packet_bytes": pub, "messages_per_day": messages_per_day, "pings_per_day": pings_per_day,
            "per_message": block(up, down), "per_day": block(day_up, day_down),
            "per_month": block(day_up * days_in_month, day_down * days_in_month), "days_in_month": days_in_month, "assumptions": assumptions}


def fill_missing(obj, sample=12345.678):
    """A copy of the JSON with every missing value (null: no live value yet) replaced by a typical number, so the size is realistic before anything is read."""
    if isinstance(obj, dict):
        return {k: fill_missing(v, sample) for k, v in obj.items()}
    if isinstance(obj, list):
        return [fill_missing(v, sample) for v in obj]
    return sample if obj is None else obj


def fmt(n):
    n = float(n)
    if n < 1e3:
        return f"{n:.0f} B"
    if n < 1e6:
        return f"{n / 1e3:.1f} KB"
    if n < 1e9:
        return f"{n / 1e6:.1f} MB"
    return f"{n / 1e9:.2f} GB"


def month_mb(est):
    """The monthly total in MB, one decimal, rounded up: the number to type into the dashboard's Data usage plan."""
    return math.ceil(est["per_month"]["total"] / 1e5) / 10.0


def report(est):
    """Plain text for the screen and for copying."""
    pm, pd, mo = est["per_message"], est["per_day"], est["per_month"]
    lines = [
        f"{'':14}{'UP (sent)':>14}{'DOWN (received)':>18}{'TOTAL':>14}",
        f"{'per message':14}{fmt(pm['up']):>14}{fmt(pm['down']):>18}{fmt(pm['total']):>14}",
        f"{'per day':14}{fmt(pd['up']):>14}{fmt(pd['down']):>18}{fmt(pd['total']):>14}",
        f"{'per ' + str(est['days_in_month']) + ' days':14}{fmt(mo['up']):>14}{fmt(mo['down']):>18}{fmt(mo['total']):>14}",
        "",
        f"For the dashboard (Data usage > Set plan, 'Estimate per month'): {month_mb(est)} MB",
        "",
        "How this was worked out:",
    ]
    lines += ["  - " + a for a in est["assumptions"]]
    return "\n".join(lines)
