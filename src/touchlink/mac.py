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
