"""Ember raw frame headers for ZLL inter-PAN (EZSP sendRawMessage*).

Layout copied from zigbee-herdsman's EZSP adapter / EmberRawFrame:

Broadcast (EmberRawFrame):
  ieeeFrameControl u16 = 0xC801, sequence u8, destPanId 0xFFFF,
  destNodeId 0xFFFF, sourcePanId = network panId, ieeeAddress u64,
  nwkFrameControl u16 = 0x000B, appFrameControl u8 = 0x0B,
  clusterId 0x1000, profileId 0xC05E, then ZCL bytes.

Unicast to IEEE (EmberIeeeRawFrame):
  ieeeFrameControl u16 = 0xCC21, sequence u8, destPanId 0xFFFF,
  destAddress u64, sourcePanId = network panId, sourceAddress u64,
  nwkFrameControl 0x000B, appFrameControl 0x03,
  cluster/profile 0x1000/0xC05E (0x0300/0x0104 for color), then ZCL bytes.

EUI64 integers use display order. Both zigpy serialization and the MAC
header on the wire use least-significant byte first.
"""

from __future__ import annotations

import re
import struct

from .const import COLOR_CONTROL_CLUSTER, MOVE_TO_COLOR, ZHA_PROFILE_ID, ZLL_COMMISSIONING_CLUSTER, ZLL_PROFILE_ID
from .frames import move_to_red

EMBER_RAW_FC_BROADCAST = 0xC801
EMBER_IEEE_RAW_FC_UNICAST = 0xCC21
NWK_FC_INTERPAN = 0x000B
APP_FC_BROADCAST = 0x0B
APP_FC_UNICAST = 0x03

_BROADCAST = struct.Struct("<HBHHHQHBHH")
_UNICAST = struct.Struct("<HBHQHQHBHH")

assert _BROADCAST.size == 24
assert _UNICAST.size == 30


def zigpy_int(value) -> int:
    """Convert zigpy objects or wire bytes; strings are in display order."""
    if value is None:
        return 0
    if isinstance(value, int):
        return int(value)
    if isinstance(value, str):
        return int(value.replace(":", ""), 16)
    wire = value if isinstance(value, (bytes, bytearray)) else value.serialize()
    return int.from_bytes(wire, "little")


def valid_target(ieee: int) -> bool:
    return 0 < ieee < 0xFFFFFFFFFFFFFFFF and ieee != 0xFFFF


def parse_target(value: str) -> int:
    if not re.fullmatch(r"(?:0[xX])?(?:[\da-fA-F]{16}|(?:[\da-fA-F]{2}:){7}[\da-fA-F]{2})", value, re.ASCII):
        raise ValueError("Expected a 16-digit IEEE address")
    ieee = zigpy_int(value)
    if not valid_target(ieee):
        raise ValueError("A single device IEEE address is required")
    return ieee


def build_broadcast(src_ieee: int, pan_id: int, zcl: bytes, seq: int = 0) -> bytes:
    return _BROADCAST.pack(
        EMBER_RAW_FC_BROADCAST,
        seq & 0xFF,
        0xFFFF,
        0xFFFF,
        pan_id,
        src_ieee,
        NWK_FC_INTERPAN,
        APP_FC_BROADCAST,
        ZLL_COMMISSIONING_CLUSTER,
        ZLL_PROFILE_ID,
    ) + zcl


def build_unicast(src_ieee: int, pan_id: int, dst_ieee: int, zcl: bytes, seq: int = 0) -> bytes:
    return _build_unicast(src_ieee, pan_id, dst_ieee, ZLL_COMMISSIONING_CLUSTER, ZLL_PROFILE_ID, zcl, seq)


def build_color_unicast(src_ieee: int, pan_id: int, dst_ieee: int, seq: int, *, tsn: int) -> bytes:
    # Keep command 0x07 inseparable from the Color Control cluster.
    return _build_unicast(src_ieee, pan_id, dst_ieee, COLOR_CONTROL_CLUSTER, ZHA_PROFILE_ID, move_to_red(tsn), seq)


def _build_unicast(
    src_ieee: int, pan_id: int, dst_ieee: int, cluster_id: int, profile_id: int, zcl: bytes, seq: int
) -> bytes:
    if not valid_target(dst_ieee) or dst_ieee == src_ieee:
        raise ValueError("Invalid destination for Touchlink unicast")
    return _UNICAST.pack(
        EMBER_IEEE_RAW_FC_UNICAST,
        seq & 0xFF,
        0xFFFF,
        dst_ieee,
        pan_id,
        src_ieee,
        NWK_FC_INTERPAN,
        APP_FC_UNICAST,
        cluster_id,
        profile_id,
    ) + zcl


_MAC_ACK_REQUEST = 0x0020
_DEST_MODE_SHORT = 0b10
_DEST_MODE_LONG = 0b11
_SOURCE_MODE_LONG = 0b11


def color_response_status(data: bytes, device: int, coordinator: int, tsn: int) -> int | None:
    """Match a unicast ZCL Default Response without admitting color frames into scan."""
    if len(data) != _UNICAST.size + 5:
        return None
    fc, _, _, dst, _, src, nwk, aps, cluster, profile = _UNICAST.unpack_from(data)
    if (fc | _MAC_ACK_REQUEST) != EMBER_IEEE_RAW_FC_UNICAST or (src, dst) != (device, coordinator):
        return None
    if (nwk, aps, cluster, profile) != (NWK_FC_INTERPAN, APP_FC_UNICAST, COLOR_CONTROL_CLUSTER, ZHA_PROFILE_ID):
        return None
    # Global server-to-client, with or without disable-default-response.
    control, sequence, command, original, status = data[_UNICAST.size:]
    if control not in (0x08, 0x18) or (sequence, command, original) != (tsn, 0x0B, MOVE_TO_COLOR):
        return None
    return status


def parse_interpan(data: bytes) -> tuple[int, bytes] | None:
    """Parse an Inter-PAN frame as delivered by EZSP macFilterMatchMessageHandler.

    The NCP hands over the full 802.15.4 frame (same layout herdsman parses in
    ezsp.ts / driver.ts): MAC header, stub NWK header, Inter-PAN APS header
    (cluster + profile) and the ZCL payload. Returns (source EUI64 as int,
    ZCL bytes) for ZLL Commissioning frames, else None.
    """
    if len(data) < 3 + 2 + 2 + 2 + 8 + 2 + 1 + 4:
        return None
    fc = struct.unpack_from("<H", data, 0)[0] & ~_MAC_ACK_REQUEST
    pos = 3  # fc + sequence
    pos += 2  # dest PAN
    dest_mode = (fc >> 10) & 0x3
    if dest_mode == _DEST_MODE_SHORT:
        pos += 2
    elif dest_mode == _DEST_MODE_LONG:
        pos += 8
    else:
        return None
    if ((fc >> 14) & 0x3) != _SOURCE_MODE_LONG:
        return None
    if len(data) < pos + 2 + 8 + 2 + 1 + 4:
        return None
    pos += 2  # source PAN
    # EUI-64 goes on air least-significant byte first.
    src_ext = int.from_bytes(data[pos : pos + 8], "little")
    pos += 8
    nwk_fc = struct.unpack_from("<H", data, pos)[0]
    pos += 2
    if nwk_fc != NWK_FC_INTERPAN:
        return None
    pos += 1  # APS frame control
    cluster_id, profile_id = struct.unpack_from("<HH", data, pos)
    pos += 4
    if profile_id != ZLL_PROFILE_ID or cluster_id != ZLL_COMMISSIONING_CLUSTER:
        return None
    return src_ext, data[pos:]
