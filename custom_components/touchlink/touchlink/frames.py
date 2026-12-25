"""ZCL frame and ZLL Commissioning payload codecs.

Verified against zigbee-herdsman cluster "touchlink" (0x1000):
  ZCL header: frame_control (0x11), tsn, command
  scanRequest:           transactionID u32, zigbeeInformation u8, touchlinkInformation u8
  identifyRequest:       transactionID u32, duration u16
  resetToFactoryNew:     transactionID u32
  scanResponse:          29 bytes base + 7 bytes only if numberOfSubDevices == 1
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from .const import MOVE_TO_COLOR, RED_X, RED_Y, TOUCHLINK_IDENTIFY_DURATION, ZCL_FC_TOUCHLINK, ZllCommand

_ZCL_HEADER = struct.Struct("<BBB")
_SCAN_REQUEST = struct.Struct("<IBB")
_IDENTIFY_REQUEST = struct.Struct("<IH")
_RESET_REQUEST = struct.Struct("<I")
_SCAN_RESPONSE_BASE = struct.Struct("<IBBBHI8sBBHHBB")
_SCAN_RESPONSE_EXTRA = struct.Struct("<BHHBB")

assert _SCAN_RESPONSE_BASE.size == 29
assert _SCAN_RESPONSE_EXTRA.size == 7


class FrameError(ValueError):
    """Raised when bytes cannot be decoded as a ZLL frame."""


@dataclass(frozen=True)
class ZclFrame:
    frame_control: int
    tsn: int
    command: int
    payload: bytes

    def encode(self) -> bytes:
        return _ZCL_HEADER.pack(self.frame_control, self.tsn, self.command) + self.payload

    @classmethod
    def decode(cls, data: bytes) -> "ZclFrame":
        if len(data) < _ZCL_HEADER.size:
            raise FrameError(f"frame too short: {len(data)} bytes")
        fc, tsn, cmd = _ZCL_HEADER.unpack_from(data, 0)
        return cls(fc, tsn, cmd, data[_ZCL_HEADER.size :])


@dataclass(frozen=True)
class ScanRequest:
    transaction_id: int
    zigbee_info: int
    zll_info: int

    def encode(self) -> bytes:
        return _SCAN_REQUEST.pack(self.transaction_id, self.zigbee_info, self.zll_info)

    @classmethod
    def decode(cls, data: bytes) -> "ScanRequest":
        if len(data) != _SCAN_REQUEST.size:
            raise FrameError(f"bad ScanRequest length: {len(data)}")
        return cls(*_SCAN_REQUEST.unpack(data))


@dataclass(frozen=True)
class IdentifyRequest:
    transaction_id: int
    duration: int = TOUCHLINK_IDENTIFY_DURATION

    def encode(self) -> bytes:
        return _IDENTIFY_REQUEST.pack(self.transaction_id, self.duration)

    @classmethod
    def decode(cls, data: bytes) -> "IdentifyRequest":
        if len(data) != _IDENTIFY_REQUEST.size:
            raise FrameError(f"bad IdentifyRequest length: {len(data)}")
        return cls(*_IDENTIFY_REQUEST.unpack(data))


@dataclass(frozen=True)
class ResetToFactoryNewRequest:
    transaction_id: int

    def encode(self) -> bytes:
        return _RESET_REQUEST.pack(self.transaction_id)

    @classmethod
    def decode(cls, data: bytes) -> "ResetToFactoryNewRequest":
        if len(data) != _RESET_REQUEST.size:
            raise FrameError(f"bad ResetToFactoryNewRequest length: {len(data)}")
        return cls(*_RESET_REQUEST.unpack(data))


@dataclass(frozen=True)
class ScanResponse:
    transaction_id: int
    rssi_correction: int
    zigbee_info: int
    zll_info: int
    key_bitmask: int
    response_id: int
    extended_pan_id: bytes
    network_update_id: int
    logical_channel: int
    pan_id: int
    network_address: int
    num_sub_devices: int
    total_group_ids: int
    # Present only when num_sub_devices == 1
    endpoint_id: int | None = None
    profile_id: int | None = None
    device_id: int | None = None
    version: int | None = None
    group_id_count: int | None = None

    @property
    def factory_new(self) -> bool:
        return bool(self.zll_info & 0x01)

    def encode(self) -> bytes:
        base = _SCAN_RESPONSE_BASE.pack(
            self.transaction_id,
            self.rssi_correction,
            self.zigbee_info,
            self.zll_info,
            self.key_bitmask,
            self.response_id,
            self.extended_pan_id,
            self.network_update_id,
            self.logical_channel,
            self.pan_id,
            self.network_address,
            self.num_sub_devices,
            self.total_group_ids,
        )
        extra = (
            _SCAN_RESPONSE_EXTRA.pack(
                self.endpoint_id, self.profile_id, self.device_id, self.version, self.group_id_count
            )
            if self.num_sub_devices == 1
            else b""
        )
        return base + extra

    @classmethod
    def decode(cls, data: bytes) -> "ScanResponse":
        if len(data) < _SCAN_RESPONSE_BASE.size:
            raise FrameError(f"bad ScanResponse length: {len(data)}")
        base = _SCAN_RESPONSE_BASE.unpack_from(data, 0)
        num_sub = base[11]
        if num_sub == 1:
            if len(data) != _SCAN_RESPONSE_BASE.size + _SCAN_RESPONSE_EXTRA.size:
                raise FrameError(f"bad ScanResponse length: {len(data)}")
            extra = _SCAN_RESPONSE_EXTRA.unpack_from(data, _SCAN_RESPONSE_BASE.size)
            return cls(*base, *extra)
        if len(data) != _SCAN_RESPONSE_BASE.size:
            raise FrameError(f"bad ScanResponse length: {len(data)}")
        return cls(*base)


def build_command(tsn: int, command: ZllCommand, payload: bytes) -> ZclFrame:
    return ZclFrame(frame_control=ZCL_FC_TOUCHLINK, tsn=tsn & 0xFF, command=int(command), payload=payload)


def move_to_red(tsn: int) -> bytes:
    """Color Control uses X, Y and transition time, not a Touchlink transaction ID."""
    payload = struct.pack("<HHH", RED_X, RED_Y, 0)
    # Cluster-specific, client to server, allow a ZCL Default Response.
    return ZclFrame(frame_control=0x01, tsn=tsn, command=MOVE_TO_COLOR, payload=payload).encode()
