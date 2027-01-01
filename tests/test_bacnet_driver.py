"""The BACnet/IP driver against a practice device made with the same library (bacpypes3), on this PC. No real BACnet device."""
import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "edge-gateway"))
from drivers import bacnet_driver  # noqa: E402

try:
    from bacpypes3.app import Application
    from bacpypes3.local.analog import AnalogInputObject
    from bacpypes3.local.device import DeviceObject
    from bacpypes3.local.networkport import NetworkPortObject
except ImportError:
    Application = None


@unittest.skipIf(Application is None, "bacpypes3 is not installed")
class PracticeDevice(unittest.TestCase):
    PORT = 47819

    def run_with_device(self, work):
        async def go():
            device = Application.from_object_list([
                DeviceObject(objectIdentifier=("device", 200), objectName="practice"),
                NetworkPortObject(f"127.0.0.1/24:{self.PORT}", objectIdentifier=("network-port", 1), objectName="port"),
                AnalogInputObject(objectIdentifier=("analog-input", 1), objectName="Temperature", presentValue=21.5)])
            await asyncio.sleep(0.2)
            try:
                return await work()
            finally:
                device.close()
                await asyncio.sleep(0.05)
        return asyncio.run(go())

    def driver(self, tags, port=None):
        return bacnet_driver.BACnetDriver("t", {"interface": {"local_ip": "127.0.0.1", "device_ip": "127.0.0.1", "device_port": port or self.PORT, "device_instance": 4001},
                                                "tags": tags})

    def tag(self, instance, key):
        return {"name": key, "mqtt_key": key, "object_type": "analogInput", "object_instance": instance}

    def test_a_value_is_read_and_an_unknown_point_does_not_stop_the_others(self):
        d = self.driver([self.tag(9, "missing"), self.tag(1, "temp")])

        async def work():
            first = await d.poll()
            await d.disconnect()
            again = await d.poll()                       # the port is free again after a disconnect
            await d.disconnect()
            return first, again
        self.assertEqual(self.run_with_device(work), ({"temp": 21.5}, {"temp": 21.5}))

    def test_an_error_answer_is_a_normal_error_and_the_object_list_can_be_read(self):
        from bacpypes3.pdu import Address
        from bacpypes3.primitivedata import ObjectIdentifier

        async def work():
            app = bacnet_driver.make_app("127.0.0.1", 4001)
            dest = Address(f"127.0.0.1:{self.PORT}")
            try:
                with self.assertRaisesRegex(RuntimeError, "unknown-object"):
                    await bacnet_driver.read_point(app, dest, ObjectIdentifier(("analogInput", 9)))
                return int(await bacnet_driver.read_point(app, dest, ObjectIdentifier(("device", 200)), "objectList", 0))
            finally:
                app.close()
                await asyncio.sleep(0.05)
        self.assertEqual(self.run_with_device(work), 3)

    def test_no_device_is_a_timeout(self):
        d = self.driver([self.tag(1, "temp")], port=self.PORT + 1)

        async def work():
            try:
                with self.assertRaises(ConnectionError):
                    await d.poll()
            finally:
                await d.disconnect()
        self.run_with_device(work)

    def test_an_address_that_is_not_this_pc_is_said_in_words(self):
        with self.assertRaisesRegex(RuntimeError, "cannot use 192.168.1.50 port 47808"):
            bacnet_driver.make_app("192.168.1.50", 4001)


if __name__ == "__main__":
    unittest.main()
