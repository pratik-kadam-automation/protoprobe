"""
bacnet_driver.py

BACnet/IP read client via bacpypes3.

This is the heaviest dependency in the driver set for a 256MB
device -- bacpypes3 brings in its own asyncio application stack and
device-discovery machinery. It's imported lazily (only if a bacnet
polling group is actually enabled in config.json) so a gateway that
never touches BACnet never pays the RAM cost of importing it.

*** VERIFY THIS AGAINST YOUR ACTUAL DEVICE ***
Tested against a practice device made with the same library on one PC
(tests/test_bacnet_driver.py), never against a real BACnet device.
Before trusting a wide read, confirm one known point first -- read a
value you can also see on the device's own display or an existing
BMS screen, and check it matches.

If BACnet load turns out to be a real problem on this hardware, the
cheaper alternative is a minimal hand-rolled Who-Is/I-Am + ReadProperty
implementation over raw UDP (mirroring what mc_driver.py does for MC
protocol) -- flagging that as a fallback path, not building it
preemptively since bacpypes3 covers correctness better for a first pass.
"""

import asyncio
import logging
import socket
from .base_driver import BaseDriver

logger = logging.getLogger("edge_collector.bacnet")


def make_app(local_ip, instance, name="edge-collector"):
    """This PC's own side of BACnet/IP: bound to local_ip, with its own device number. Raises RuntimeError in words when that address cannot be used
    (the library itself would keep trying without a word)."""
    try:
        from bacpypes3.app import Application
        from bacpypes3.local.device import DeviceObject
        from bacpypes3.local.networkport import NetworkPortObject
    except ImportError:
        raise RuntimeError("bacpypes3 not installed -- pip install bacpypes3 (consider whether this device has RAM headroom for it)")
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind((local_ip, 47808))
    except OSError as exc:
        raise RuntimeError(f"cannot use {local_ip} port 47808 on this PC: {exc.strerror or exc}. Is it this PC's own address, and is no other BACnet program running?")
    return Application.from_object_list([
        DeviceObject(objectIdentifier=("device", int(instance)), objectName=name),
        NetworkPortObject(f"{local_ip}/24", objectIdentifier=("network-port", 1), objectName=name + "-port")])


async def read_point(app, dest, oid, prop="presentValue", index=None, timeout=3.0):
    """One property. An error answer of the device ("unknown object") becomes a normal RuntimeError: in the library it is a BaseException, which would end the program."""
    from bacpypes3.apdu import ErrorRejectAbortNack
    try:
        return await asyncio.wait_for(app.read_property(dest, oid, prop, index), timeout=timeout)
    except ErrorRejectAbortNack as exc:
        raise RuntimeError(f"the device answered: {exc}")


class BACnetDriver(BaseDriver):
    def __init__(self, group_id, group_config):
        super().__init__(group_id, group_config)
        self.app = None
        self._bacpypes3 = None
        self._dest = None
        self._device_oid = None

    async def connect(self):
        try:
            import bacpypes3
            from bacpypes3.pdu import Address
            from bacpypes3.primitivedata import ObjectIdentifier
        except ImportError:
            raise RuntimeError(
                "bacpypes3 not installed -- pip install bacpypes3 "
                "(consider whether this device has RAM headroom for it)"
            )

        self._bacpypes3 = bacpypes3
        iface = self.config["interface"]

        device_ip = iface.get("device_ip")
        if not device_ip:
            raise RuntimeError(
                f"[{self.group_id}] BACnet interface config is missing 'device_ip' "
                f"(the target device's own IP address -- distinct from 'local_ip', "
                f"which is this client's own bind address)"
            )
        self.app = make_app(iface["local_ip"], iface["device_instance"])
        port = iface.get("device_port", 47808)
        self._dest = Address(f"{device_ip}:{port}")

        remote_instance = iface.get("remote_device_instance")
        if remote_instance is not None:
            self._device_oid = ObjectIdentifier(("device", int(remote_instance)))

        self.connected = True
        logger.info("Connected: %s", self.group_id)

    async def disconnect(self):
        if self.app:
            self.app.close()
            self.app = None
            await asyncio.sleep(0.05)          # the library closes its socket in the next round of the loop; a new connection needs the port free
        self.connected = False

    async def poll(self) -> dict:
        if not self.connected:
            await self.connect()

        from bacpypes3.primitivedata import ObjectIdentifier

        results = {}
        for tag in self.config["tags"]:
            try:
                oid = ObjectIdentifier((tag["object_type"], tag["object_instance"]))
                value = await read_point(self.app, self._dest, oid)
                scaled = self.apply_scaling(
                    float(value), tag.get("multiplier", 1.0), tag.get("offset", 0.0)
                )
                results[tag["mqtt_key"]] = scaled
            except asyncio.TimeoutError:
                self.connected = False
                raise ConnectionError(f"[{self.group_id}] BACnet read timeout")
            except Exception as e:
                logger.warning(
                    "[%s] tag %s read error: %s", self.group_id, tag["name"], e
                )
        return results
