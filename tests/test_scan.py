import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "touchlink"))

from touchlink.const import SCAN_CHANNELS, ZllCommand
from touchlink.frames import (
    ResetToFactoryNewRequest,
    ScanResponse,
    ZclFrame,
    build_command,
)
from touchlink.scenarios import ResetRefused, ResetUnconfirmed, color_identify, factory_reset, identify, scan
from touchlink.transport import ColorResult, FakeTransport, ReceivedFrame

DEVICE_EXT = 0x00158D0001234567


def _scan_response_payload(transaction_id: int) -> bytes:
    return ScanResponse(
        transaction_id=transaction_id,
        rssi_correction=20,
        zigbee_info=0x00,
        zll_info=0x11,
        key_bitmask=0x0004,
        response_id=1,
        extended_pan_id=b"\x00" * 8,
        network_update_id=0,
        logical_channel=11,
        pan_id=0x0000,
        network_address=0x0000,
        num_sub_devices=1,
        total_group_ids=0,
        endpoint_id=11,
        profile_id=0xC05E,
        device_id=0x0102,
        version=1,
        group_id_count=0,
    ).encode()


def _responder(kind, target, zcl):
    frame = ZclFrame.decode(zcl)
    if frame.command != ZllCommand.SCAN_REQUEST:
        return ()
    if kind == "broadcast" and target != 11:
        return ()  # device listens only on its own channel
    tx = int.from_bytes(frame.payload[:4], "little")
    reply = build_command(0, ZllCommand.SCAN_RESPONSE, _scan_response_payload(tx)).encode()
    return [ReceivedFrame(channel=target if kind == "broadcast" else 0, rssi=-50, src_ext=DEVICE_EXT, data=reply)]


class TestScan(unittest.IsolatedAsyncioTestCase):
    async def test_finds_device_on_zll_channels_and_restores(self):
        t = FakeTransport(responder=_responder)
        devices = await scan(t, timeout=0.05, transaction_id=0x12345678)
        broadcasts = [(c, z) for k, c, z in t.sent if k == "broadcast"]
        self.assertEqual([c for c, _ in broadcasts], list(SCAN_CHANNELS))
        self.assertEqual(list(SCAN_CHANNELS)[:4], [11, 15, 20, 25])
        self.assertEqual(len(devices), 1)
        dev = devices[0]
        self.assertEqual(dev.src_ext, DEVICE_EXT)
        self.assertEqual(dev.channel, 11)
        self.assertTrue(dev.response.factory_new)
        self.assertEqual(t.restored, 1)

    async def test_ignores_foreign_transaction_and_garbage(self):
        t = FakeTransport()

        def responder(kind, target, zcl):
            frame = ZclFrame.decode(zcl)
            tx = int.from_bytes(frame.payload[:4], "little")
            other = build_command(0, ZllCommand.SCAN_RESPONSE, _scan_response_payload(tx + 1)).encode()
            return [
                ReceivedFrame(channel=target, rssi=-40, src_ext=DEVICE_EXT, data=b"garbage"),
                ReceivedFrame(channel=target, rssi=-40, src_ext=DEVICE_EXT, data=other),
            ]

        t._responder = responder
        self.assertEqual(await scan(t, timeout=0.03, transaction_id=5), [])

    async def test_skips_frames_without_sender(self):
        t = FakeTransport()

        def responder(kind, target, zcl):
            frame = ZclFrame.decode(zcl)
            tx = int.from_bytes(frame.payload[:4], "little")
            reply = build_command(0, ZllCommand.SCAN_RESPONSE, _scan_response_payload(tx)).encode()
            return [ReceivedFrame(channel=target, rssi=-40, src_ext=None, data=reply)]

        t._responder = responder
        self.assertEqual(await scan(t, timeout=0.03, transaction_id=5), [])


class TestIdentifyAndReset(unittest.IsolatedAsyncioTestCase):
    async def test_color_only_after_fresh_response_and_no_retry(self):
        for delivery in (True, None):
            t = FakeTransport(responder=_responder, unicast_delivery=delivery)
            self.assertEqual(await color_identify(t, DEVICE_EXT, 11, transaction_id=7), ColorResult(delivery, None))
            self.assertEqual([kind for kind, _, _ in t.sent], ["broadcast", "color"])
            self.assertEqual(t.sent[1][1], DEVICE_EXT)
            self.assertEqual(t.restored, 1)

    async def test_color_requires_matching_ieee_channel_and_transaction(self):
        t = FakeTransport(unicast_delivery=True)
        for channel, addr, tx in [(11, DEVICE_EXT + 1, 7), (15, DEVICE_EXT, 7), (11, DEVICE_EXT, 6)]:
            reply = build_command(0, ZllCommand.SCAN_RESPONSE, _scan_response_payload(tx)).encode()
            t.inject(ReceivedFrame(channel, -50, addr, reply))
        with self.assertRaisesRegex(RuntimeError, "не ответило"):
            await color_identify(t, DEVICE_EXT, 11, transaction_id=7)
        self.assertEqual([kind for kind, _, _ in t.sent], ["broadcast"])
        self.assertEqual(t.restored, 1)

    async def test_identify_sends_scan_then_identify_unicast(self):
        t = FakeTransport(responder=_responder, unicast_delivery=True)
        self.assertIs(await identify(t, DEVICE_EXT, 11, transaction_id=7), True)
        kinds = [(k, target, ZclFrame.decode(z).command) for k, target, z in t.sent]
        self.assertEqual(kinds[0][0], "broadcast")
        self.assertEqual(kinds[-1], ("unicast", DEVICE_EXT, ZllCommand.IDENTIFY_REQUEST))
        self.assertEqual(len(t.sent), 2)
        self.assertEqual(t.sent[-1][2], bytes.fromhex("11 00 06 07 00 00 00 ff ff"))
        self.assertEqual(t.restored, 1)

    async def test_identify_requires_fresh_response_from_target_on_channel(self):
        t = FakeTransport(unicast_delivery=True)
        for channel, addr, tx in [(11, DEVICE_EXT + 1, 7), (15, DEVICE_EXT, 7), (11, DEVICE_EXT, 6)]:
            reply = build_command(0, ZllCommand.SCAN_RESPONSE, _scan_response_payload(tx)).encode()
            t.inject(ReceivedFrame(channel, -50, addr, reply))
        with self.assertRaisesRegex(RuntimeError, "Identify не отправлен"):
            await identify(t, DEVICE_EXT, 11, transaction_id=7)
        self.assertEqual([kind for kind, _, _ in t.sent], ["broadcast"])
        self.assertEqual(t.restored, 1)

    async def test_identify_stops_listening_after_selected_response(self):
        t = FakeTransport(unicast_delivery=True)
        reply = build_command(0, ZllCommand.SCAN_RESPONSE, _scan_response_payload(7)).encode()
        for addr in (DEVICE_EXT + 1, DEVICE_EXT, DEVICE_EXT + 2):
            t.inject(ReceivedFrame(11, -50, addr, reply))
        await identify(t, DEVICE_EXT, 11, transaction_id=7)
        self.assertEqual(t.sent[-1][1], DEVICE_EXT)
        self.assertEqual(t._inbox.qsize(), 1)

    async def test_factory_reset_flow(self):
        t = FakeTransport(responder=_responder, unicast_delivery=True)
        await factory_reset(t, DEVICE_EXT, 11, transaction_id=9, identify_wait=0)
        cmds = [ZclFrame.decode(z).command for k, _, z in t.sent if k == "unicast"]
        self.assertEqual(cmds, [ZllCommand.IDENTIFY_REQUEST, ZllCommand.RESET_TO_FACTORY_NEW_REQUEST])
        reset_frame = ZclFrame.decode(t.sent[-1][2])
        self.assertEqual(ResetToFactoryNewRequest.decode(reset_frame.payload), ResetToFactoryNewRequest(9))
        self.assertEqual(t.sent[-1][1], DEVICE_EXT)
        self.assertEqual(t.restored, 1)

    async def test_factory_reset_refuses_unknown_device(self):
        t = FakeTransport(responder=_responder, unicast_delivery=True)
        with self.assertRaises(ResetRefused):
            await factory_reset(t, 0x00158D0009999999, 11, transaction_id=9, identify_wait=0)
        self.assertEqual([k for k, _, _ in t.sent], ["broadcast"])
        self.assertEqual(t.restored, 1)

    async def test_factory_reset_refuses_wrong_channel(self):
        t = FakeTransport(responder=_responder)
        with self.assertRaises(ResetRefused):
            await factory_reset(t, DEVICE_EXT, 15, transaction_id=9, identify_wait=0)
        self.assertEqual([k for k, _, _ in t.sent], ["broadcast"])
        self.assertEqual(t.restored, 1)

    async def test_factory_reset_refuses_without_targeted_scan_response(self):
        t = FakeTransport(unicast_delivery=True)
        with self.assertRaises(ResetRefused):
            await factory_reset(t, DEVICE_EXT, 15, transaction_id=9, identify_wait=0)
        self.assertEqual([k for k, _, _ in t.sent], ["broadcast"])
        self.assertEqual(t.restored, 1)

    async def test_factory_reset_refuses_unknown_identify_delivery(self):
        t = FakeTransport(responder=_responder)
        with self.assertRaises(ResetRefused):
            await factory_reset(t, DEVICE_EXT, 11, transaction_id=9, identify_wait=0)
        cmds = [ZclFrame.decode(z).command for k, _, z in t.sent if k == "unicast"]
        self.assertEqual(cmds, [ZllCommand.IDENTIFY_REQUEST])
        self.assertEqual(t.restored, 1)

    async def test_reset_delivery_unknown_does_not_retry(self):
        def responder(kind, target, zcl):
            if ZclFrame.decode(zcl).command == ZllCommand.RESET_TO_FACTORY_NEW_REQUEST:
                t.unicast_delivery = None
            return _responder(kind, target, zcl)

        t = FakeTransport(responder=responder, unicast_delivery=True)
        with self.assertRaises(ResetUnconfirmed):
            await factory_reset(t, DEVICE_EXT, 11, transaction_id=9, identify_wait=0)
        self.assertEqual([ZclFrame.decode(z).command for _, _, z in t.sent], [0, 6, 7])
        self.assertEqual(t.restored, 1)

    async def test_invalid_target_never_transmits(self):
        for addr, channel in [(0, 11), (0xFFFF, 11), (2**64 - 1, 11), (DEVICE_EXT, 27)]:
            t = FakeTransport(unicast_delivery=True)
            with self.assertRaises(ResetRefused):
                await factory_reset(t, addr, channel)
            self.assertEqual(t.sent, [])


if __name__ == "__main__":
    unittest.main()
