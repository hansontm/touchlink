"""EZSP (Silicon Labs) transport for ZLL inter-PAN via bellows.

Verified against bellows 1.3.0 and zigbee-herdsman's EZSP driver:
- raw send: sendRawMessageExtended(message, priority, useCca) (0x0051) on v8+,
  sendRawMessage(messageContents) on older; message = Ember raw frame header
  (see mac.py) + ZCL bytes;
- channel switch: setLogicalAndRadioChannel(channel) exists for v8..v14;
- incoming ZLL frames: incomingMessageHandler with apsFrame.profileId == 0xC05E
  (herdsman path); sender EUI64 only available on EZSP >= 14.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..const import ZLL_PROFILE_ID
from ..mac import build_broadcast, build_unicast
from ..transport import ReceivedFrame, Transport

LOGGER = logging.getLogger(__name__)


class EzspError(RuntimeError):
    pass


def _to_int(value: Any) -> int | None:
    """zigpy EUI64 / PanId / enum to int."""
    if value is None:
        return None
    if isinstance(value, int):
        return int(value)
    if isinstance(value, (bytes, bytearray)):
        return int.from_bytes(value, "little")
    serialize = getattr(value, "serialize", None)
    if callable(serialize):
        try:
            return int.from_bytes(serialize(), "little")
        except Exception:  # noqa: BLE001
            pass
    try:
        return int(str(value).replace(":", "").replace("0x", ""), 16)
    except ValueError:
        return None


class EzspTransport(Transport):
    def __init__(self, ezsp: Any, ieee: int, pan_id: int, channel: int = 0, restore_delay: float = 2.0) -> None:
        self._ezsp = ezsp
        self._ieee = ieee
        self._pan_id = pan_id
        self._network_channel = channel or 0
        self._restore_delay = restore_delay
        self._channel = self._network_channel
        self._seq = 0
        self._queue: asyncio.Queue[ReceivedFrame] = asyncio.Queue()
        version = getattr(ezsp, "ezsp_version", None)
        self._version = int(version) if version is not None else 8
        self._cb_id = ezsp.add_callback(self._on_callback)

    def close(self) -> None:
        self._ezsp.remove_callback(self._cb_id)

    def _next_seq(self) -> int:
        self._seq = (self._seq + 1) & 0xFF
        return self._seq

    @staticmethod
    def _status(result: Any) -> int:
        status = result[0] if isinstance(result, (list, tuple)) else result
        return int(status)

    async def set_channel(self, channel: int) -> None:
        result = await self._ezsp.setLogicalAndRadioChannel(channel)
        if self._status(result) != 0:
            raise EzspError(f"setLogicalAndRadioChannel({channel}) failed: {int(self._status(result))}")
        self._channel = channel

    async def restore_channel(self) -> None:
        """Switch the radio back to the ZHA network channel."""
        if self._network_channel and self._channel != self._network_channel:
            try:
                await self.set_channel(self._network_channel)
            finally:
                # Give the stack time to settle, as herdsman does (3 s there).
                await asyncio.sleep(self._restore_delay)

    async def send_interpan_broadcast(self, channel: int, zcl: bytes) -> None:
        frame = build_broadcast(self._ieee, self._pan_id, zcl, self._next_seq())
        await self._send_raw(frame)

    async def send_interpan_unicast(self, dst_ext: int, zcl: bytes) -> None:
        frame = build_unicast(self._ieee, self._pan_id, dst_ext, zcl, self._next_seq())
        await self._send_raw(frame)

    async def _send_raw(self, frame: bytes) -> None:
        if self._version >= 8:
            result = await self._ezsp.sendRawMessageExtended(message=frame, priority=0, useCca=False)
        else:
            result = await self._ezsp.sendRawMessage(messageContents=frame)
        if self._status(result) != 0:
            raise EzspError(f"raw send failed, status={self._status(result)}")

    def _on_callback(self, frame_name: str, args: tuple) -> None:
        if frame_name == "incomingMessageHandler":
            aps = args[1]
            if getattr(aps, "profileId", None) != ZLL_PROFILE_ID:
                return
            if self._version >= 14:
                src_ext, rssi, message = _to_int(args[3]), args[7], args[-1]
            else:
                src_ext, rssi, message = None, args[3], args[-1]
            self._queue.put_nowait(
                ReceivedFrame(
                    channel=self._channel,
                    rssi=_to_int(rssi) or 0,
                    src_ext=src_ext,
                    data=bytes(message),
                )
            )
        elif frame_name == "macPassthroughMessageHandler":
            # Fallback path: args = (messageType, lqi, rssi, contents)
            rssi = args[2] if len(args) >= 4 and isinstance(args[2], int) else 0
            self._queue.put_nowait(
                ReceivedFrame(channel=self._channel, rssi=rssi, src_ext=None, data=bytes(args[-1]))
            )

    async def receive_interpan(self) -> ReceivedFrame:
        return await self._queue.get()
