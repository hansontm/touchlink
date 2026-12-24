import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "touchlink"))

from touchlink.backends.ezsp import (
    INTERPAN_MAC_FILTER_TOUCHLINK,
    INTERPAN_MAC_FILTER_TOUCHLINK_LOCAL,
    EzspError,
    EzspTransport,
    _encode_filters,
)
from touchlink.mac import build_broadcast, build_unicast
from touchlink.transport import ReceivedFrame


class FakeAps:
    profileId = 0xC05E


class FakePacketInfo:
    def __init__(self, rssi):
        self.lastHopRssi = rssi


class FakeEzsp:
    def __init__(self, version=13, status=0, set_value_statuses=None, tx_status=0, tx_report=True):
        self.ezsp_version = version
        self.status = status
        self.tx_status = tx_status
        self.tx_report = tx_report
        self.sent_extended = []
        self.sent_legacy = []
        self.channels = []
        self.values = []
        # list of statuses returned for successive setValue(MAC_FILTER_LIST) calls; last one repeats
        self.set_value_statuses = list(set_value_statuses or [0])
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

    def _tx_complete(self, message):
        if not self.tx_report:
            return
        if self.ezsp_version >= 14:
            self.emit("rawTransmitCompleteHandler", (message, self.tx_status))
        else:
            self.emit("rawTransmitCompleteHandler", (self.tx_status,))

    async def sendRawMessageExtended(self, message, priority, useCca):
        self.sent_extended.append((message, priority, useCca))
        if self.status == 0:
            self._tx_complete(message)
        return [self.status]

    async def sendRawMessage(self, messageContents):
        self.sent_legacy.append(messageContents)
        if self.status == 0:
            self._tx_complete(messageContents)
        return [self.status]

    async def setLogicalAndRadioChannel(self, channel):
        self.channels.append(channel)
        return [self.status]

    async def setValue(self, valueId, value):
        self.values.append((valueId, bytes(value)))
        idx = min(len(self.values) - 1, len(self.set_value_statuses) - 1)
        return [self.set_value_statuses[idx]]


class TestEzspTransport(unittest.IsolatedAsyncioTestCase):
    async def test_broadcast_uses_extended_and_ember_header(self):
        ezsp = FakeEzsp(version=13)
        t = EzspTransport(ezsp, ieee=0x1122334455667788, pan_id=0x1234)
        await t.send_interpan_broadcast(11, b"\x11\x00\x00")
        self.assertEqual(len(ezsp.sent_extended), 1)
        msg, prio, cca = ezsp.sent_extended[0]
        self.assertEqual(prio, 0)
        self.assertTrue(cca)
        self.assertEqual(msg[:2], b"\x01\xc8")  # 0xC801
        self.assertEqual(msg[-3:], b"\x11\x00\x00")
        t.close()

    async def test_unicast_uses_ieee_raw_header(self):
        ezsp = FakeEzsp()
        t = EzspTransport(ezsp, ieee=0x1122334455667788, pan_id=0x1234)
        await t.send_interpan_unicast(0x0807060504030201, b"\x11\x00\x07")
        msg = ezsp.sent_extended[0][0]
        self.assertEqual(msg[:2], b"\x21\xcc")  # 0xCC21
        self.assertEqual(msg[5:13], b"\x01\x02\x03\x04\x05\x06\x07\x08")
        t.close()

    async def test_legacy_send_on_old_ezsp(self):
        ezsp = FakeEzsp(version=4)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        await t.send_interpan_broadcast(11, b"\x00")
        self.assertEqual(len(ezsp.sent_legacy), 1)
        t.close()

    async def test_send_error_status_raises(self):
        t = EzspTransport(FakeEzsp(status=0x51), ieee=1, pan_id=1)
        with self.assertRaises(EzspError):
            await t.send_interpan_broadcast(11, b"\x00")
        t.close()

    async def test_set_channel_installs_full_mac_filter_list(self):
        ezsp = FakeEzsp()
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        await t.set_channel(15)
        self.assertEqual(ezsp.channels, [15])
        self.assertEqual(len(ezsp.values), 1)
        value_id, value = ezsp.values[0]
        self.assertEqual(value_id, 0x09)
        # full list + MAC_FILTER_MATCH_END, encoded as LE uint16 entries
        self.assertEqual(value[-2:], b"\x00\x80")
        self.assertGreater(len(value), 24)
        t.close()

    async def test_single_filter_firmware_switches_local_and_nonlocal(self):
        # First four candidate lists rejected, the 2-byte single Touchlink filter accepted.
        ezsp = FakeEzsp(set_value_statuses=[1, 1, 1, 1, 1, 0])
        t = EzspTransport(ezsp, ieee=1, pan_id=1, channel=20)
        await t.set_channel(15)
        self.assertEqual(ezsp.values[-1], (0x09, _encode_filters((INTERPAN_MAC_FILTER_TOUCHLINK,))))
        await t.set_channel(20)  # own network channel -> local filter
        self.assertEqual(ezsp.values[-1], (0x09, _encode_filters((INTERPAN_MAC_FILTER_TOUCHLINK_LOCAL,))))
        await t.restore_channel()
        # back to the default non-local filter after restore
        self.assertEqual(ezsp.values[-1], (0x09, _encode_filters((INTERPAN_MAC_FILTER_TOUCHLINK,))))
        t.close()

    async def test_channel_switch_retries_while_mac_busy(self):
        ezsp = FakeEzsp()
        calls = {"n": 0}
        original = ezsp.setLogicalAndRadioChannel

        async def flaky(channel):
            calls["n"] += 1
            if calls["n"] < 3:
                return [0x11]  # MAC busy
            return await original(channel)

        ezsp.setLogicalAndRadioChannel = flaky
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        await t.set_channel(15)
        self.assertEqual(ezsp.channels, [15])
        self.assertEqual(calls["n"], 3)
        t.close()

    async def test_receives_zll_via_mac_filter_match_v13(self):
        ezsp = FakeEzsp(version=13)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        await t.set_channel(20)
        raw = build_unicast(0x00158D0001234567, 0x0000, 0x1122334455667788, b"\x11\x00\x01\xaa", seq=3)
        # v<14: (filterIndexMatch, legacyPassthroughType, lastHopLqi, lastHopRssi, messageContents)
        ezsp.emit("macFilterMatchMessageHandler", (0, 0, 200, -42, raw))
        frame = await asyncio.wait_for(t.receive_interpan(), 0.1)
        self.assertEqual(
            frame,
            ReceivedFrame(channel=20, rssi=-42, src_ext=0x00158D0001234567, data=b"\x11\x00\x01\xaa"),
        )
        t.close()
        self.assertEqual(ezsp.callbacks, {})

    async def test_receives_zll_via_mac_filter_match_v14(self):
        ezsp = FakeEzsp(version=14)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        await t.set_channel(20)
        raw = build_broadcast(0x00158D0001234567, 0x0000, b"\x11\x00\x01", seq=3)
        # v14+: (filterIndexMatch, legacyPassthroughType, packetInfo, messageContents)
        ezsp.emit("macFilterMatchMessageHandler", (0, 0, FakePacketInfo(-30), raw))
        frame = await asyncio.wait_for(t.receive_interpan(), 0.1)
        self.assertEqual(
            frame,
            ReceivedFrame(channel=20, rssi=-30, src_ext=0x00158D0001234567, data=b"\x11\x00\x01"),
        )
        t.close()

    async def test_ignores_non_zll_mac_filter_frame(self):
        ezsp = FakeEzsp(version=13)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        ezsp.emit("macFilterMatchMessageHandler", (0, 0, 200, -42, b"\x01\x02\x03"))
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(t.receive_interpan(), 0.05)
        t.close()

    async def test_receives_zll_incoming_on_v14(self):
        ezsp = FakeEzsp(version=14)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        await t.set_channel(20)
        ezsp.emit("incomingMessageHandler", (0, FakeAps(), None, 0xAABB, 0, 0, 200, -42, 0, b"\x11\x00\x01"))
        frame = await asyncio.wait_for(t.receive_interpan(), 0.1)
        self.assertEqual(frame, ReceivedFrame(channel=20, rssi=-42, src_ext=0xAABB, data=b"\x11\x00\x01"))
        t.close()
        self.assertEqual(ezsp.callbacks, {})

    async def test_unicast_confirmed_by_raw_transmit_complete(self):
        ezsp = FakeEzsp(version=14, tx_status=0)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        self.assertIs(await t.send_interpan_unicast(0x00158D0001234567, b"\x11\x00\x07"), True)
        t.close()

    async def test_unicast_not_delivered_raises(self):
        # 0x66 = ZIGBEE_DELIVERY_FAILED: no MAC ACK from the target
        ezsp = FakeEzsp(version=14, tx_status=0x66)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        with self.assertRaises(EzspError):
            await t.send_interpan_unicast(0x00158D0001234567, b"\x11\x00\x07")
        self.assertTrue(any("not delivered" in line for line in t.diag))
        t.close()

    async def test_unknown_tx_status_treated_as_unknown(self):
        # EZSP v19 / NCP 9.1.1.0 reported status 0x01000000: not a valid SL
        # status (wire bytes 00 00 00 01), so delivery must stay unknown
        # instead of raising "not delivered".
        ezsp = FakeEzsp(version=19, tx_status=0x01000000)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        self.assertIsNone(await t.send_interpan_unicast(0x00158D0001234567, b"\x11\x00\x07"))
        self.assertTrue(any("unrecognized" in line for line in t.diag))
        self.assertTrue(any("rawTransmitCompleteHandler" in line for line in t.diag))
        t.close()

    async def test_known_delivery_failure_on_v19(self):
        # 0x0C02 = SL_STATUS_ZIGBEE_DELIVERY_FAILED
        ezsp = FakeEzsp(version=19, tx_status=0x0C02)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        with self.assertRaises(EzspError):
            await t.send_interpan_unicast(0x00158D0001234567, b"\x11\x00\x07")
        self.assertTrue(any("ZIGBEE_DELIVERY_FAILED" in line for line in t.diag))
        t.close()

    async def test_tx_complete_legacy_single_arg(self):
        ezsp = FakeEzsp(version=4, tx_status=0)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        self.assertIs(await t.send_interpan_unicast(0x00158D0001234567, b"\x11\x00\x07"), True)
        t.close()

    async def test_no_tx_complete_returns_none_and_stops_waiting(self):
        ezsp = FakeEzsp(version=14, tx_report=False)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        t._tx_timeout = 0.02
        self.assertIsNone(await t.send_interpan_unicast(1, b"\x11"))
        self.assertIsNone(await t.send_interpan_unicast(1, b"\x11"))
        self.assertFalse(t._tx_wait)
        self.assertTrue(any("rawTransmitCompleteHandler" in line for line in t.diag))
        t.close()

    async def test_ignores_non_zll_profile(self):
        class OtherAps:
            profileId = 0x0000

        ezsp = FakeEzsp(version=14)
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        ezsp.emit("incomingMessageHandler", (0, OtherAps(), None, 1, 0, 0, 200, -42, 0, b"x"))
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(t.receive_interpan(), 0.05)
        t.close()


if __name__ == "__main__":
    unittest.main()
