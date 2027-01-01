"""opcua_client.py -- a READ-ONLY OPC UA session for the OPC UA test screen. No screen code here.

It can find a server's endpoints, connect (with or without security and a user name), browse, read a node's details and watch live
values through a subscription. It has no write and no method call: ProtoProbe never changes a PLC.

The session owns one asyncio loop on a background thread, so one connection is reused for every click and a slow server never freezes the window
(the screen calls these from a worker thread).
"""

import asyncio
import datetime
import hashlib
import os
import socket
import threading
from pathlib import Path

from asyncua import Client, ua
from asyncua.crypto import security_policies
from asyncua.crypto.cert_gen import setup_self_signed_certificate
from cryptography.x509.oid import ExtendedKeyUsageOID

APP_URI = "urn:protoprobe:client"
OBJECTS = "i=85"
TIMEOUT = 8
_MODES = {"None": "None", "Sign": "Sign", "SignAndEncrypt": "Sign & Encrypt"}
_TOKENS = {"Anonymous": "anonymous", "UserName": "user name", "Certificate": "certificate"}


class OpcError(Exception):
    """A plain sentence for the screen."""


def explain(error):
    """The server's or network's reason, in words an engineer can act on."""
    text = f"{type(error).__name__}: {error}"
    for needle, words in (("BadUserAccessDenied", "The server refused this user name or password."),
                          ("BadIdentityTokenRejected", "The server does not accept this kind of login. Pick another endpoint, or type a user name."),
                          ("BadIdentityTokenInvalid", "The server does not accept this kind of login. Pick another endpoint, or type a user name."),
                          ("BadSecurityChecksFailed", "The server rejected this PC's certificate. Trust \"ProtoProbe\" in the server's certificate list, then connect again."),
                          ("BadCertificateUntrusted", "The server does not trust this PC's certificate yet. Trust \"ProtoProbe\" on the server, then connect again."),
                          ("ConnectionRefused", "Nothing is listening at this address and port."),
                          ("TimeoutError", "No answer from the server. Check the address, the port and the firewall."),
                          ("gaierror", "That host name cannot be found.")):
        if needle in text:
            return words
    return text


def thumbprint(der):
    return hashlib.sha1(der).hexdigest().upper() if der else ""


def endpoint_rows(endpoints):
    """[{policy, mode, label, logins, certificate, thumbprint, level}], the most secure first."""
    rows = []
    for e in endpoints:
        policy = e.SecurityPolicyUri.rsplit("#", 1)[-1]
        mode = e.SecurityMode.name.rstrip("_")
        logins = sorted({_TOKENS.get(t.TokenType.name, t.TokenType.name) for t in e.UserIdentityTokens})
        label = "No security" if mode == "None" else f"{policy.replace('_', ' ')}, {_MODES.get(mode, mode)}"
        der = bytes(e.ServerCertificate or b"")
        rows.append({"policy": policy.replace("_", ""), "mode": mode, "label": label, "logins": logins,
                     "certificate": der, "thumbprint": thumbprint(der), "level": e.SecurityLevel})
    rows.sort(key=lambda r: (r["mode"] == "None", -r["level"], r["label"]))
    return rows


class Session:
    def __init__(self, cert_dir):
        self.cert_dir = cert_dir
        self.client = None
        self.sub = None
        self.watched = {}           # node id -> monitored item handle
        self.values = {}            # node id -> (value, status, source time)
        self.lost = ""              # why the server went away, until the next connect
        self._loop = None
        self._thread = None

    # --- the loop -----------------------------------------------------------------------------------------
    def _run(self, coro, timeout=TIMEOUT + 4):
        if self._loop is None:
            self._loop = asyncio.new_event_loop()
            self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
            self._thread.start()
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return future.result(timeout)
        except OpcError:
            raise
        except Exception as e:
            future.cancel()
            raise OpcError(explain(e)) from e

    @property
    def connected(self):
        return self.client is not None

    # --- find and connect ---------------------------------------------------------------------------------
    def endpoints(self, url):
        async def go():
            return endpoint_rows(await Client(url=url, timeout=TIMEOUT).connect_and_get_server_endpoints())
        return self._run(go())

    def _files(self):
        os.makedirs(self.cert_dir, exist_ok=True)
        return os.path.join(self.cert_dir, "protoprobe-key.pem"), os.path.join(self.cert_dir, "protoprobe-cert.der")

    def connect(self, url, row=None, user="", password=""):
        """`row` is one of endpoints(); None or a "None" mode means no security. The password is used for this connection only."""
        self.close()

        async def go():
            client = Client(url=url, timeout=TIMEOUT)
            client.application_uri = APP_URI
            if user:
                client.set_user(user)
                client.set_password(password)
            if row and row["mode"] != "None":
                key, cert = self._files()
                await setup_self_signed_certificate(Path(key), Path(cert), APP_URI, socket.gethostname(),
                                                    [ExtendedKeyUsageOID.CLIENT_AUTH], {"commonName": "ProtoProbe"})
                policy = getattr(security_policies, "SecurityPolicy" + row["policy"], None)
                if policy is None:
                    raise OpcError(f"ProtoProbe does not support the security policy {row['policy']}. Pick another endpoint.")
                # the certificate the person was shown is the one used, not whatever the server sends next
                await client.set_security(policy, cert, key, server_certificate=row["certificate"], mode=getattr(ua.MessageSecurityMode, row["mode"]))
            client.connection_lost_callback = self._on_lost
            await client.connect()
            self.client = client
        self._run(go(), timeout=20)

    async def _on_lost(self, error):
        self.lost = "The connection to the server was lost. The values shown are old: connect again."

    def close(self):
        client, self.client, self.sub = self.client, None, None
        self.lost = ""
        self.watched, self.values = {}, {}
        if client is not None:
            try:
                self._run(client.disconnect(), timeout=5)
            except OpcError:
                pass

    def shutdown(self):
        self.close()
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(2)
            if not self._thread.is_alive():
                self._loop.close()
            self._loop = self._thread = None

    def _need(self):
        if self.client is None:
            raise OpcError("Not connected.")
        return self.client

    # --- read -----------------------------------------------------------------------------------------------
    def browse(self, node_id=OBJECTS):
        """[{node_id, name, kind}] under a node. kind: "Object" or "Variable" (methods are not shown: ProtoProbe never calls one)."""
        client = self._need()

        async def go():
            found = await client.get_node(node_id).get_children_descriptions()
            return [{"node_id": d.NodeId.to_string(), "name": d.DisplayName.Text or d.BrowseName.Name, "kind": d.NodeClass.name}
                    for d in found if d.NodeClass.name in ("Object", "Variable")]
        return self._run(go())

    def details(self, node_id):
        """[(name, text)] for one node."""
        client = self._need()

        async def go():
            node = client.get_node(node_id)
            out = [("Node id", node_id), ("Browse name", (await node.read_browse_name()).to_string())]
            kind = (await node.read_node_class()).name
            out.append(("Kind", kind))
            text = (await node.read_description()) if hasattr(node, "read_description") else None
            if text is not None and getattr(text, "Text", None):
                out.append(("Description", text.Text))
            if kind == "Variable":
                value = await node.read_data_value(raise_on_bad_status=False)
                out += [("Value", show(value.Value.Value if value.Value else None)), ("Status", value.StatusCode.name),
                        ("Data type", (await node.read_data_type_as_variant_type()).name), ("Time at source", _time(value.SourceTimestamp))]
                access = await node.get_user_access_level()
                out.append(("Server says you may write it", "yes (ProtoProbe never writes)" if ua.AccessLevel.CurrentWrite in access else "no"))
            return out
        return self._run(go())

    # --- watch -------------------------------------------------------------------------------------------
    def datachange_notification(self, node, value, data):
        item = data.monitored_item.Value
        self.values[node.nodeid.to_string()] = (value, item.StatusCode.name, item.SourceTimestamp)

    def watch(self, node_id, period_ms=500):
        client = self._need()
        if node_id in self.watched:
            return

        async def go():
            if self.sub is None:
                self.sub = await client.create_subscription(period_ms, self)
            self.watched[node_id] = await self.sub.subscribe_data_change(client.get_node(node_id))
        self._run(go())

    def unwatch(self, node_id):
        handle = self.watched.pop(node_id, None)
        self.values.pop(node_id, None)
        if handle is not None and self.sub is not None:
            self._run(self.sub.unsubscribe(handle))


def show(value):
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.6g}"
    text = str(value)
    return text if len(text) <= 80 else text[:77] + "..."


def _time(stamp):
    if not isinstance(stamp, datetime.datetime):
        return ""
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=datetime.timezone.utc)
    return stamp.astimezone().strftime("%H:%M:%S")
