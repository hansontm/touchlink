import asyncio
import sys
import unittest
from pathlib import Path

from bellows.ezsp.v19 import EZSPv19
from zigpy.types import EUI64

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "touchlink"))

from touchlink.backends.ezsp import (
    INTERPAN_MAC_FILTER_TOUCHLINK,
    INTERPAN_MAC_FILTER_TOUCHLINK_LOCAL,
    EzspError,
    EzspTransport,
    _encode_filters,
)
from touchlink.const import ZllCommand
from touchlink.frames import ScanResponse, build_command
from touchlink.mac import build_broadcast, build_unicast, parse_target, zigpy_int
from touchlink.scenarios import color_identify, factory_reset
from touchlink.transport import ColorResult, ReceivedFrame


class FakeAps:
    profileId = 0xC05E
    clusterId = 0x1000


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
    def test_zigpy_eui64_conversion_preserves_wire_address(self):
        ieee = EUI64.convert("00:15:8d:00:01:23:45:67")
        ieee_int = zigpy_int(ieee)
        self.assertEqual(ieee_int, 0x00158D0001234567)
        self.assertEqual(parse_target(str(ieee)), ieee_int)
        self.assertEqual(parse_target("0x00158d0001234567"), ieee_int)
        for invalid in ("ffff", "ffffffffffffffff", "0000000000000000", "00:158d0001234567"):
            with self.assertRaises(ValueError):
                parse_target(invalid)
        broadcast = build_broadcast(ieee_int, 0x1234, b"")
        unicast = build_unicast(1, 0x1234, ieee_int, b"")
        self.assertEqual(broadcast[9:17], bytes.fromhex("67452301008d1500"))
        self.assertEqual(unicast[5:13], bytes.fromhex("67452301008d1500"))

    async def test_color_on_v19_never_sends_commissioning_reset(self):
        ezsp = FakeEzsp(version=19)
        device = 0x00124B000A9C7B2C
        t = EzspTransport(ezsp, ieee=1, pan_id=0x1234, channel=15, restore_delay=0)
        self.addCleanup(t.close)
        reply = build_command(
            0,
            ZllCommand.SCAN_RESPONSE,
            ScanResponse(
                transaction_id=7,
                rssi_correction=20,
                zigbee_info=0,
                zll_info=0x10,
                key_bitmask=4,
                response_id=1,
                extended_pan_id=b"\0" * 8,
                network_update_id=0,
                logical_channel=11,
                pan_id=0,
                network_address=0,
                num_sub_devices=1,
                total_group_ids=0,
                endpoint_id=11,
                profile_id=0xC05E,
                device_id=0x0102,
                version=1,
                group_id_count=0,
            ).encode(),
        ).encode()
        t._queue.put_nowait(ReceivedFrame(11, -31, device, reply))
        self.assertEqual(await color_identify(t, device, 11, transaction_id=7), ColorResult(True, None))
        scan, color = [frame for frame, _, _ in ezsp.sent_extended]
        self.assertEqual(scan[20:27], bytes.fromhex("00 10 5e c0 11 00 00"))
        self.assertEqual(color[:2], bytes.fromhex("21 cc"))
        self.assertEqual(color[5:13], device.to_bytes(8, "little"))
        self.assertEqual(color[26:30], bytes.fromhex("00 03 04 01"))
        self.assertEqual(color[30:], bytes.fromhex("01 07 07 00 a0 00 50 00 00"))
        self.assertEqual(ezsp.channels, [11, 15])

    async def test_color_default_response_matches_only_current_request(self):
        ezsp = FakeEzsp(version=19)
        t = EzspTransport(ezsp, ieee=1, pan_id=0x1234, channel=11)
        self.addCleanup(t.close)
        header = build_unicast(2, 0x2222, 1, b"")[:26] + bytes.fromhex("00 03 04 01")
        for status in (0, 0x81):
            def complete(frame):
                reply = header + bytes.fromhex("18 42 0b 07") + bytes([status])
                # Wrong destination, source, cluster, profile, direction, TSN or command.
                for index in (5, 15, 26, 28, 30, 31, 32, 33):
                    wrong = bytearray(reply)
                    wrong[index] ^= 1
                    wrong[-1] = 0xFF
                    ezsp.emit("macFilterMatchMessageHandler", (38, 0, FakePacketInfo(-31), wrong))
                ezsp.emit("macFilterMatchMessageHandler", (38, 0, FakePacketInfo(-31), reply))
                ezsp.emit("rawTransmitCompleteHandler", (frame, 0))

            ezsp._tx_complete = complete
            self.assertEqual(await t.send_color_unicast(2, tsn=0x42), ColorResult(True, status))
            self.assertIsNone(t._color_pending)
            self.assertTrue(t._queue.empty())

    async def test_color_failure_clears_listener_and_restores_channel(self):
        ezsp = FakeEzsp(version=19)
        t = EzspTransport(ezsp, ieee=1, pan_id=1, channel=15, restore_delay=0)
        self.addCleanup(t.close)
        reply = bytes.fromhex("19 00 01 07 00 00 00") + bytes(25)
        t._queue.put_nowait(ReceivedFrame(11, -31, 2, reply))
        ezsp._tx_complete = lambda frame: ezsp.emit("rawTransmitCompleteHandler", (frame, 0x40 if frame[2] == 2 else 0))
        with self.assertRaisesRegex(EzspError, "MAC_NO_ACK"):
            await color_identify(t, 2, 11, transaction_id=7)
        self.assertIsNone(t._color_pending)
        self.assertEqual(ezsp.channels, [11, 15])

    async def test_reset_through_bellows_v19_wire_callbacks(self):
        ezsp = FakeEzsp(version=19)
        protocol = ezsp._protocol = EZSPv19(ezsp.emit, None)
        original = protocol.COMMANDS_BY_ID[0x98]
        device = 0x00158D0001234567
        coordinator = 0x1122334455667788
        t = EzspTransport(ezsp, ieee=coordinator, pan_id=0x1234, channel=15, restore_delay=0)
        self.addCleanup(t.close)

        def complete(frame):
            # Silicon Labs #69: status first, no length prefix.
            protocol(bytes.fromhex("00 90 01 98 00 00 00 00 00") + frame)
            if frame[:2] == b"\x01\xc8":
                # Real v19 schema: filter value, passthrough, SlRxPacketInfo, LVBytes.
                info = bytes(12) + bytes([200, 214]) + bytes(4)
                zcl = bytes.fromhex("19 42 01") + frame[27:31] + bytes(25)
                reply = build_unicast(device, 0x2222, coordinator, zcl)
                protocol(bytes.fromhex("01 90 01 46 00 26 00 00") + info + bytes([len(reply)]) + reply)

        ezsp._tx_complete = complete
        await factory_reset(t, device, 11, transaction_id=0x12345678, identify_wait=0)
        frames = [frame for frame, _, _ in ezsp.sent_extended]
        self.assertEqual([frames[0][26], frames[1][32], frames[2][32]], [0, 6, 7])
        for frame in frames[1:]:
            self.assertEqual(frame[5:13], device.to_bytes(8, "little"))
            self.assertEqual(frame[15:23], coordinator.to_bytes(8, "little"))
            self.assertEqual(frame[33:37], bytes.fromhex("78563412"))
        self.assertEqual(ezsp.channels, [11, 15])
        self.assertTrue(any("rssi=-42" in line for line in t.diag))
        self.assertIs(protocol.COMMANDS_BY_ID[0x98], original)

    async def test_v19_standard_callback_and_status_first_failure(self):
        ezsp = FakeEzsp(version=19)
        protocol = ezsp._protocol = EZSPv19(ezsp.emit, None)
        original = protocol.COMMANDS_BY_ID[0x98]
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        self.addCleanup(t.close)
        header = bytes.fromhex("00 90 01 98 00")
        ezsp._tx_complete = lambda msg: protocol(header + bytes([len(msg)]) + msg + bytes(4))
        self.assertIs(await t.send_interpan_unicast(2, b"\x11\x00\x06"), True)
        ezsp._tx_complete = lambda msg: protocol(header + bytes.fromhex("40 00 00 00") + msg)
        with self.assertRaisesRegex(EzspError, "MAC_NO_ACK"):
            await t.send_interpan_unicast(2, b"\x11\x00\x06")
        self.assertIs(protocol.COMMANDS_BY_ID[0x98], original)

    async def test_v19_unrelated_completion_cannot_authorize_reset(self):
        ezsp = FakeEzsp(version=19)
        protocol = ezsp._protocol = EZSPv19(ezsp.emit, None)
        original = protocol.COMMANDS_BY_ID[0x98]
        t = EzspTransport(ezsp, ieee=1, pan_id=1)
        self.addCleanup(t.close)
        t._tx_timeout = 0.02
        ezsp._tx_complete = lambda msg: ezsp.emit("rawTransmitCompleteHandler", (msg[:-1], 0))
        self.assertIsNone(await t.send_interpan_unicast(2, b"\x11\x00\x06"))
        self.assertIs(protocol.COMMANDS_BY_ID[0x98], original)

    async def test_broadcast_uses_extended_and_ember_header(self):
        ezsp = FakeEzsp(version=13)
        t = EzspTransport(ezsp, ieee=0x1122334455667788, pan_id=0x1234)
        await t.send_interpan_broadcast(11, b"\x11\x00\x00")
        self.assertEqual(len(ezsp.sent_extended), 1)
        msg, prio, cca = ezsp.sent_extended[0]
        self.assertEqual(prio, 1)  # EmberTransmitPriority.NORMAL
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
        self.assertIsNone(await t.send_interpan_unicast(2, b"\x11"))
        self.assertIsNone(await t.send_interpan_unicast(2, b"\x11"))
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
