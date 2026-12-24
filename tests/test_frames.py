import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "touchlink"))

from touchlink.const import ZCL_FC_TOUCHLINK, ZllCommand
from touchlink.frames import (
    FrameError,
    IdentifyRequest,
    ResetToFactoryNewRequest,
    ScanRequest,
    ScanResponse,
    ZclFrame,
    build_command,
)
from touchlink.mac import build_broadcast, build_unicast, parse_interpan

# Expected values mirrored from zigbee-herdsman (zspec/zcl + ezsp driver)
EXPECTED_BROADCAST_HEADER = bytes.fromhex(
    "01c8"  # ieeeFrameControl 0xC801
    "07"  # sequence
    "ffff"  # destPanId
    "ffff"  # destNodeId
    "3412"  # sourcePanId 0x1234
    "8877665544332211"  # ieeeAddress
    "0b00"  # nwkFrameControl 0x000B
    "0b"  # appFrameControl 0x0B
    "0010"  # clusterId 0x1000
    "5ec0"  # profileId 0xC05E
)
EXPECTED_UNICAST_HEADER = bytes.fromhex(
    "21cc"  # ieeeFrameControl 0xCC21
    "09"  # sequence
    "ffff"  # destPanId
    "0102030405060708"  # destAddress
    "3412"  # sourcePanId
    "8877665544332211"  # sourceAddress
    "0b00"  # nwkFrameControl
    "03"  # appFrameControl 0x03
    "0010"  # clusterId
    "5ec0"  # profileId
)


class TestZclFrame(unittest.TestCase):
    def test_roundtrip_and_fc(self):
        frame = build_command(0, ZllCommand.SCAN_REQUEST, b"\x01\x02")
        self.assertEqual(frame.frame_control, ZCL_FC_TOUCHLINK)
        self.assertEqual(frame.frame_control, 0x11)
        self.assertEqual(ZclFrame.decode(frame.encode()), frame)

    def test_too_short(self):
        with self.assertRaises(FrameError):
            ZclFrame.decode(b"\x00\x00")

    def test_command_ids(self):
        self.assertEqual(ZllCommand.SCAN_REQUEST, 0x00)
        self.assertEqual(ZllCommand.SCAN_RESPONSE, 0x01)
        self.assertEqual(ZllCommand.IDENTIFY_REQUEST, 0x06)
        self.assertEqual(ZllCommand.RESET_TO_FACTORY_NEW_REQUEST, 0x07)


class TestEmberRawFrames(unittest.TestCase):
    def test_broadcast_header(self):
        raw = build_broadcast(0x1122334455667788, 0x1234, b"\xaa\xbb", seq=7)
        self.assertEqual(raw[:24], EXPECTED_BROADCAST_HEADER)
        self.assertEqual(raw[24:], b"\xaa\xbb")

    def test_unicast_header(self):
        raw = build_unicast(0x1122334455667788, 0x1234, 0x0807060504030201, b"\xcc", seq=9)
        self.assertEqual(raw[:30], EXPECTED_UNICAST_HEADER)
        self.assertEqual(raw[30:], b"\xcc")

    def test_parse_interpan_unicast_roundtrip(self):
        # The NCP hands the received frame back in the same EmberIeeeRawFrame layout.
        raw = build_unicast(0x0807060504030201, 0x1234, 0x1122334455667788, b"\x11\x00\x01", seq=5)
        self.assertEqual(parse_interpan(raw), (0x0807060504030201, b"\x11\x00\x01"))

    def test_parse_interpan_broadcast_roundtrip(self):
        raw = build_broadcast(0x00158D0001234567, 0x1234, b"\x11\x00\x01", seq=5)
        self.assertEqual(parse_interpan(raw), (0x00158D0001234567, b"\x11\x00\x01"))

    def test_parse_interpan_rejects_other_profile_or_short(self):
        raw = build_broadcast(1, 0x1234, b"\x00", seq=1)
        bad = bytearray(raw)
        bad[22:24] = (0x0000).to_bytes(2, "little")  # profileId
        self.assertIsNone(parse_interpan(bytes(bad)))
        self.assertIsNone(parse_interpan(raw[:10]))
        self.assertIsNone(parse_interpan(b""))


class TestPayloads(unittest.TestCase):
    def test_scan_request_roundtrip(self):
        req = ScanRequest(0xDEADBEEF, 0x04, 0x12)
        self.assertEqual(req.encode().hex(), "efbeadde0412")
        self.assertEqual(ScanRequest.decode(req.encode()), req)

    def test_scan_request_bad_length(self):
        with self.assertRaises(FrameError):
            ScanRequest.decode(b"\x00" * 5)

    def test_identify_request(self):
        req = IdentifyRequest(0x01020304, 0xFFFF)
        self.assertEqual(req.encode().hex(), "04030201ffff")
        self.assertEqual(IdentifyRequest.decode(req.encode()), req)

    def test_reset_request(self):
        req = ResetToFactoryNewRequest(0x01020304)
        self.assertEqual(req.encode().hex(), "04030201")
        self.assertEqual(ResetToFactoryNewRequest.decode(req.encode()), req)

    def _response(self, num_sub=1):
        return ScanResponse(
            transaction_id=0xDEADBEEF,
            rssi_correction=20,
            zigbee_info=0x00,
            zll_info=0x11,
            key_bitmask=0x0004,
            response_id=0x01020304,
            extended_pan_id=bytes(range(8)),
            network_update_id=3,
            logical_channel=11,
            pan_id=0x1234,
            network_address=0x5678,
            num_sub_devices=num_sub,
            total_group_ids=2,
            endpoint_id=11 if num_sub == 1 else None,
            profile_id=0xC05E if num_sub == 1 else None,
            device_id=0x0102 if num_sub == 1 else None,
            version=1 if num_sub == 1 else None,
            group_id_count=1 if num_sub == 1 else None,
        )

    def test_scan_response_single_endpoint_36_bytes(self):
        rsp = self._response(1)
        raw = rsp.encode()
        self.assertEqual(len(raw), 36)
        decoded = ScanResponse.decode(raw)
        self.assertEqual(decoded, rsp)
        self.assertTrue(decoded.factory_new)

    def test_scan_response_multi_endpoint_29_bytes(self):
        rsp = self._response(2)
        raw = rsp.encode()
        self.assertEqual(len(raw), 29)
        decoded = ScanResponse.decode(raw)
        self.assertEqual(decoded, rsp)
        self.assertIsNone(decoded.endpoint_id)

    def test_scan_response_bad_length(self):
        with self.assertRaises(FrameError):
            ScanResponse.decode(b"\x00" * 10)
        with self.assertRaises(FrameError):
            ScanResponse.decode(b"\x00" * 30)
        with self.assertRaises(FrameError):
            ScanResponse.decode(b"\x00" * 32)  # num_sub_devices == 0 but 32 bytes


if __name__ == "__main__":
    unittest.main()
