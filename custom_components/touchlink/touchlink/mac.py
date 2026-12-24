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
  clusterId 0x1000, profileId 0xC05E, then ZCL bytes.

TODO(verify): EUI64 byte order in Ember frames (we pack little-endian like
EmberEUI64) and whether incoming frames carry the same header.
"""

from __future__ import annotations

import struct

from .const import ZLL_COMMISSIONING_CLUSTER, ZLL_PROFILE_ID

EMBER_RAW_FC_BROADCAST = 0xC801
EMBER_IEEE_RAW_FC_UNICAST = 0xCC21
NWK_FC_INTERPAN = 0x000B
APP_FC_BROADCAST = 0x0B
APP_FC_UNICAST = 0x03

_BROADCAST = struct.Struct("<HBHHHQHBHH")
_UNICAST = struct.Struct("<HBHQHQHBHH")

assert _BROADCAST.size == 24
assert _UNICAST.size == 30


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
    return _UNICAST.pack(
        EMBER_IEEE_RAW_FC_UNICAST,
        seq & 0xFF,
        0xFFFF,
        dst_ieee,
        pan_id,
        src_ieee,
        NWK_FC_INTERPAN,
        APP_FC_UNICAST,
        ZLL_COMMISSIONING_CLUSTER,
        ZLL_PROFILE_ID,
    ) + zcl


_MAC_ACK_REQUEST = 0x0020
_DEST_MODE_SHORT = 0b10
_DEST_MODE_LONG = 0b11
_SOURCE_MODE_LONG = 0b11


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
    # EUI-64 goes on air least-significant byte first (EmberEUI64.serialize reverses).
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
