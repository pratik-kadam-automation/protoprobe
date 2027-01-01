"""opcua_sim.py -- a simulated OPC UA server on THIS PC (127.0.0.1 only), for practising the OPC UA test screen without a PLC.

The values are made up and change every half second. Every variable is read-only.
"""

import asyncio
import datetime
import math
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path

from asyncua import Server, ua
from asyncua.crypto.cert_gen import setup_self_signed_certificate
from cryptography.x509.oid import ExtendedKeyUsageOID

PORT = 4841
USER, PASSWORD = "demo", "demo"          # practice login of this simulator only; it protects nothing
_URI = "urn:protoprobe:simulator"


class _Users:
    def get_user(self, iserver, username=None, password=None, certificate=None):
        from asyncua.crypto.permission_rules import User, UserRole
        if username is None or (username, password) == (USER, PASSWORD):
            return User(role=UserRole.User)
        return None


def values(t):
    """{name: value} of the demo machine at time t."""
    running = int(t / 30) % 4 != 3
    return {"Speed": round(2.1 + 0.3 * math.sin(t / 7), 2) if running else 0.0,
            "Temperature": round(1480 + 15 * math.sin(t / 11), 1),
            "Water_Flow": round(320 + 20 * math.sin(t / 5), 1),
            "Running": running,
            "Billet_Count": int(t / 20) % 100000}


class Simulator:
    def __init__(self, port=PORT, secure=True, clock=time.time):
        self.port, self.secure, self.clock = port, secure, clock
        self.url = f"opc.tcp://127.0.0.1:{port}/protoprobe/sim"
        self._thread = self._loop = self._stop = None
        self.error = ""

    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        """Returns when the server is listening; raises OSError with the reason if it cannot."""
        ready = threading.Event()
        self.error = ""

        def work():
            self._loop = asyncio.new_event_loop()
            try:
                self._loop.run_until_complete(self._serve(ready))
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"
            finally:
                ready.set()
                self._loop.close()
        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()
        if not ready.wait(30) or self.error:
            self.stop()
            raise OSError(self.error or "the simulator did not start")

    async def _serve(self, ready):
        server = Server(user_manager=_Users())
        await server.init()
        server.set_endpoint(self.url)
        server.set_server_name("ProtoProbe simulator")
        await server.set_application_uri(_URI)
        policies = [ua.SecurityPolicyType.NoSecurity]
        if self.secure:
            folder = Path(tempfile.mkdtemp(prefix="protoprobe-opcsim-"))
            key, cert = folder / "key.pem", folder / "cert.der"
            await setup_self_signed_certificate(key, cert, _URI, socket.gethostname(), [ExtendedKeyUsageOID.SERVER_AUTH], {"commonName": "ProtoProbe simulator"})
            await server.load_certificate(str(cert))
            await server.load_private_key(str(key))
            shutil.rmtree(folder, ignore_errors=True)
            policies.append(ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt)
        server.set_security_policy(policies)
        ns = await server.register_namespace("urn:protoprobe:demo")
        machine = await server.nodes.objects.add_object(ua.NodeId("Demo_Caster", ns), ua.QualifiedName("Demo_Caster", ns))
        nodes = {}
        for name, value in values(self.clock()).items():
            kind = ua.VariantType.Boolean if isinstance(value, bool) else ua.VariantType.UInt32 if isinstance(value, int) else ua.VariantType.Float
            nodes[name] = (await machine.add_variable(ua.NodeId(f"Demo_Caster.{name}", ns), ua.QualifiedName(name, ns), value, varianttype=kind), kind)
        self._stop = asyncio.Event()
        async with server:
            ready.set()
            while not self._stop.is_set():
                for name, value in values(self.clock()).items():
                    node, kind = nodes[name]
                    await node.write_value(ua.DataValue(ua.Variant(value, kind), SourceTimestamp=datetime.datetime.now(datetime.timezone.utc)))
                try:
                    await asyncio.wait_for(self._stop.wait(), 0.5)
                except asyncio.TimeoutError:
                    pass

    def stop(self):
        if self._loop is not None and self._stop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._stop.set)
        if self._thread is not None:
            self._thread.join(5)
        self._thread = self._stop = None
