import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "touchlink"))

from touchlink.backends.ezsp import EzspError, EzspTransport
from touchlink.transport import ReceivedFrame


class FakeAps:
    profileId = 0xC05E


class FakeEzsp:
    def __init__(self, version=13, status=0):
        self.ezsp_version = version
        self.status = status
        self.sent_extended = []
        self.sent_legacy = []
        self.channels = []
        self.callbacks = {}
        self._next = 0

    def add_callback(self, cb):
        self._next += 1
        self.callbacks[self._next] = cb
        return self._next

    def remove_callback(self, id_):
        return self.callbacks.pop(id_)

    def emit(self, name, args):
        for cb in list(self.callbacks.values()):
            cb(name, args)

    async def sendRawMessageExtended(self, message, priority, useCca):
        self.sent_extended.append((message, priority, useCca))
        return [self.status]

    async def sendRawMessage(self, messageContents):
        self.sent_legacy.append(messageContents)
        return [self.status]

    async def setLogicalAndRadioChannel(self, channel):
        self.channels.append(channel)
        return [self.status]


class TestEzspTransport(unittest.IsolatedAsyncioTestCase):
    async def test_broadcast_uses_extended_and_ember_header(self):
        ezsp = FakeEzsp(version=13)
        t = EzspTransport(ezsp, ieee=0x1122334455667788, pan_id=0x1234)
        await t.send_interpan_broadcast(11, b"\x11\x00\x00")
        self.assertEqual(len(ezsp.sent_extended), 1)
        msg, prio, cca = ezsp.sent_extended[0]
        self.assertEqual(prio, 0)
        self.assertEqual(msg[:2], b"\x01\xc8")  # 0xC801
        self.assertEqual(msg[-3:], b"\x11\x00\x00")

    async def test_unicast_uses_ieee_raw_header(self):
        ezsp = FakeEzsp()
        t = EzspTransport(ezsp, ieee=0x1122334455667788, pan_id=0x1234)
        await t.send_interpan_unicast(0x0807060504030201, b"\x11\x00\x07")
        msg = ezsp.sent_extended[0][0]
        self.assertEqual(msg[:2], b"\x21\xcc")  # 0xCC21
        self.assertEqual(msg[5:13], b"\x01\x02\x03\x04\x05\x06\x07\x08")

    async def test_legacy_send_on_old_ezsp(self):
        ezsp = FakeEzsp(version=4)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        await t.send_interpan_broadcast(11, b"\x00")
        self.assertEqual(len(ezsp.sent_legacy), 1)

    async def test_send_error_status_raises(self):
        t = EzspTransport(FakeEzsp(status=0x51), ieee=1, pan_id=1)
        with self.assertRaises(EzspError):
            await t.send_interpan_broadcast(11, b"\x00")

    async def test_set_channel(self):
        ezsp = FakeEzsp()
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        await t.set_channel(15)
        self.assertEqual(ezsp.channels, [15])

    async def test_receives_zll_incoming_on_v14(self):
        ezsp = FakeEzsp(version=14)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        await t.set_channel(20)
        ezsp.emit("incomingMessageHandler", (0, FakeAps(), None, 0xAABB, 0, 0, 200, -42, 0, b"\x11\x00\x01"))
        frame = await asyncio.wait_for(t.receive_interpan(), 0.1)
        self.assertEqual(frame, ReceivedFrame(channel=20, rssi=-42, src_ext=0xAABB, data=b"\x11\x00\x01"))
        t.close()
        self.assertEqual(ezsp.callbacks, {})

    async def test_ignores_non_zll_profile(self):
        class OtherAps:
            profileId = 0x0000

        ezsp = FakeEzsp(version=14)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        ezsp.emit("incomingMessageHandler", (0, OtherAps(), None, 1, 0, 0, 200, -42, 0, b"x"))
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(t.receive_interpan(), 0.05)


if __name__ == "__main__":
    unittest.main()
