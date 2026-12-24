"""EZSP (Silicon Labs) transport for ZLL inter-PAN via bellows.

Verified against bellows 1.3.0, zigbee-herdsman's EZSP driver and issue
Koenkk/zigbee-herdsman#1968 (Touchlink on EmberZNet):
- raw send: sendRawMessageExtended(message, priority, useCca) (0x0051) on v8+,
  sendRawMessage(messageContents) on older; message = Ember raw frame header
  (see mac.py) + ZCL bytes;
- channel switch: setLogicalAndRadioChannel(channel), retried while the MAC is
  busy completing a raw transmission;
- incoming ZLL frames: the NCP delivers them via macFilterMatchMessageHandler
  (full 802.15.4 frame), but ONLY when the InterPAN MAC filters are present in
  the NCP MAC filter list (EZSP_VALUE_MAC_FILTER_LIST, set with setValue).
  Without the filter EmberZNet silently drops all InterPAN responses.
  Some firmware (e.g. 8.2.2) accepts a single filter entry only: then the
  filter is switched per channel between non-local and local source PAN.
- incomingMessageHandler with profile 0xC05E is kept as a fallback path.
"""

from __future__ import annotations

import asyncio
import logging
import struct
from typing import Any

from ..const import ZLL_PROFILE_ID
from ..mac import build_broadcast, build_unicast, parse_interpan
from ..transport import ReceivedFrame, Transport

LOGGER = logging.getLogger(__name__)

_EZSP_VALUE_MAC_FILTER_LIST = 0x09

# EmberMacFilterMatchData bits (Silabs mac-types.h), same as the Silabs
# interpan plugin filter list and zigbee-herdsman issue #1968.
_MAC_FILTER_MATCH_ENABLED = 0x0000
_MAC_FILTER_ON_PAN_DEST_LOCAL = 0x0001
_MAC_FILTER_ON_PAN_DEST_BROADCAST = 0x0002
_MAC_FILTER_ON_PAN_SOURCE_NON_LOCAL = 0x0004
_MAC_FILTER_ON_PAN_SOURCE_LOCAL = 0x0008
_MAC_FILTER_ON_DEST_BROADCAST_SHORT = 0x0000
_MAC_FILTER_ON_DEST_UNICAST_SHORT = 0x0010
_MAC_FILTER_ON_DEST_UNICAST_LONG = 0x0020
_MAC_FILTER_MATCH_END = 0x8000

INTERPAN_MAC_FILTER_LIST: tuple[int, ...] = tuple(
    _MAC_FILTER_MATCH_ENABLED | pan_dest | pan_source | dest
    for pan_dest in (_MAC_FILTER_ON_PAN_DEST_LOCAL, _MAC_FILTER_ON_PAN_DEST_BROADCAST)
    for pan_source in (_MAC_FILTER_ON_PAN_SOURCE_NON_LOCAL, _MAC_FILTER_ON_PAN_SOURCE_LOCAL)
    for dest in (
        _MAC_FILTER_ON_DEST_BROADCAST_SHORT,
        _MAC_FILTER_ON_DEST_UNICAST_SHORT,
        _MAC_FILTER_ON_DEST_UNICAST_LONG,
    )
)
# Minimal Touchlink filter: responses from devices in another network.
INTERPAN_MAC_FILTER_TOUCHLINK = (
    _MAC_FILTER_ON_PAN_DEST_BROADCAST | _MAC_FILTER_ON_PAN_SOURCE_NON_LOCAL | _MAC_FILTER_ON_DEST_UNICAST_LONG
)
# Same, but for responses from devices joined to our own network (local source PAN).
INTERPAN_MAC_FILTER_TOUCHLINK_LOCAL = (
    _MAC_FILTER_ON_PAN_DEST_BROADCAST | _MAC_FILTER_ON_PAN_SOURCE_LOCAL | _MAC_FILTER_ON_DEST_UNICAST_LONG
)

_CHANNEL_SET_ATTEMPTS = 10
_CHANNEL_SET_RETRY = 0.1


class EzspError(RuntimeError):
    pass


def _encode_filters(entries: tuple[int, ...] | list[int]) -> bytes:
    return b"".join(struct.pack("<H", entry) for entry in entries)


def _to_int(value: Any) -> int | None:
    """zigpy EUI64 / PanId / enum to int.

    EUI64 is a FixedList whose serialize() gives the display-order bytes
    (e.g. 00 12 4b ...), so bytes are interpreted big-endian: the resulting
    int is the usual 0x00124b... value, and packing it with struct '<Q' puts
    the EUI64 on air least-significant byte first, like EmberEUI64 does.
    """
    if value is None:
        return None
    if isinstance(value, int):
        return int(value)
    if isinstance(value, (bytes, bytearray)):
        return int.from_bytes(value, "big")
    serialize = getattr(value, "serialize", None)
    if callable(serialize):
        try:
            return int.from_bytes(serialize(), "big")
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
        self._filters_ready = False
        self._single_filter = False
        self._current_filter: int | None = None
        self._seen_callbacks: set[str] = set()
        self._tx_waiters: list[asyncio.Future[int | None]] = []
        self._tx_timeout = 0.3
        self._tx_timeouts = 0
        self._tx_wait = True
        self._tx_ok = 0
        self._tx_failed = 0
        self._send_ok = 0
        self.diag: list[str] = []
        self._cb_id = ezsp.add_callback(self._on_callback)
        self._diag(f"EZSP version {self._version}, network channel {self._network_channel}")
        LOGGER.debug("Touchlink: EzspTransport created, EZSP v%s, channel %s", self._version, self._network_channel)

    def _diag(self, message: str) -> None:
        self.diag.append(message)
        LOGGER.warning("Touchlink diag: %s", message)

    async def _read_ncp_version(self) -> None:
        get_value = getattr(self._ezsp, "getValue", None)
        if get_value is None:
            return
        try:
            result = await get_value(0x11)  # VALUE_VERSION_INFO
        except Exception as err:  # noqa: BLE001
            self._diag(f"NCP version read failed: {err}")
            return
        try:
            status = self._status(result)
            data = bytes(result[1]) if len(result) > 1 else b""
        except Exception:  # noqa: BLE001
            return
        if status == 0 and len(data) >= 7:
            build = int.from_bytes(data[0:2], "little")
            major, minor, patch, special = data[2], data[3], data[4], data[5]
            self._diag(f"NCP firmware {major}.{minor}.{patch}.{special} build {build}")

    def close(self) -> None:
        self._ezsp.remove_callback(self._cb_id)

    def _next_seq(self) -> int:
        self._seq = (self._seq + 1) & 0xFF
        return self._seq

    @staticmethod
    def _status(result: Any) -> int:
        status = result[0] if isinstance(result, (list, tuple)) else result
        return int(status)

    async def _ensure_filters(self) -> None:
        """Install the InterPAN MAC filter list on the NCP (once per transport)."""
        if self._filters_ready:
            return
        self._filters_ready = True
        await self._read_ncp_version()
        set_value = getattr(self._ezsp, "setValue", None)
        if set_value is None:
            self._diag("bellows has no setValue; cannot install InterPAN MAC filters")
            return
        candidates: list[tuple[tuple[int, ...], bool]] = [
            (INTERPAN_MAC_FILTER_LIST + (_MAC_FILTER_MATCH_END,), False),
            (INTERPAN_MAC_FILTER_LIST, False),
            ((INTERPAN_MAC_FILTER_TOUCHLINK, INTERPAN_MAC_FILTER_TOUCHLINK_LOCAL, _MAC_FILTER_MATCH_END), False),
            ((INTERPAN_MAC_FILTER_TOUCHLINK, INTERPAN_MAC_FILTER_TOUCHLINK_LOCAL), False),
            ((INTERPAN_MAC_FILTER_TOUCHLINK, _MAC_FILTER_MATCH_END), True),
            ((INTERPAN_MAC_FILTER_TOUCHLINK,), True),
        ]
        for entries, single in candidates:
            try:
                result = await set_value(_EZSP_VALUE_MAC_FILTER_LIST, _encode_filters(entries))
            except Exception as err:  # noqa: BLE001
                self._diag(f"setValue(MAC_FILTER_LIST) failed: {err}")
                return
            status = self._status(result)
            if status == 0:
                self._single_filter = single
                self._current_filter = entries[0] if single else None
                self._diag(f"MAC filter list installed: {len(entries)} entries, single={single}")
                return
            LOGGER.debug("Touchlink: MAC filter list with %d entries rejected (status=%d)", len(entries), status)
        self._diag("NCP rejected all InterPAN MAC filter lists; scan responses may not arrive")

    async def _select_filter(self, channel: int) -> None:
        """With a single-entry firmware filter, pick local/non-local for the channel."""
        if not self._single_filter:
            return
        local = bool(self._network_channel) and channel == self._network_channel
        entry = INTERPAN_MAC_FILTER_TOUCHLINK_LOCAL if local else INTERPAN_MAC_FILTER_TOUCHLINK
        if entry == self._current_filter:
            return
        try:
            result = await self._ezsp.setValue(_EZSP_VALUE_MAC_FILTER_LIST, _encode_filters((entry,)))
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("Touchlink: failed to switch MAC filter: %s", err)
            return
        if self._status(result) == 0:
            self._current_filter = entry
        else:
            LOGGER.debug("Touchlink: failed to switch MAC filter (status=%d)", self._status(result))

    async def set_channel(self, channel: int) -> None:
        await self._ensure_filters()
        await self._select_filter(channel)
        for attempt in range(1, _CHANNEL_SET_ATTEMPTS + 1):
            result = await self._ezsp.setLogicalAndRadioChannel(channel)
            status = self._status(result)
            if status == 0:
                self._channel = channel
                LOGGER.debug("Touchlink: radio channel set to %d", channel)
                return
            LOGGER.debug(
                "Touchlink: setLogicalAndRadioChannel(%d) status=%d (attempt %d)", channel, status, attempt
            )
            await asyncio.sleep(_CHANNEL_SET_RETRY)
        self._diag(f"setLogicalAndRadioChannel({channel}) failed: status={status}")
        raise EzspError(f"setLogicalAndRadioChannel({channel}) failed: status={status}")

    async def restore_channel(self) -> None:
        """Switch the radio back to the ZHA network channel."""
        if self._network_channel and self._channel != self._network_channel:
            try:
                await self.set_channel(self._network_channel)
            finally:
                # Give the stack time to settle, as herdsman does (3 s there).
                await asyncio.sleep(self._restore_delay)
        await self._select_filter(0)

    async def send_interpan_broadcast(self, channel: int, zcl: bytes) -> None:
        frame = build_broadcast(self._ieee, self._pan_id, zcl, self._next_seq())
        LOGGER.debug("Touchlink: TX broadcast on ch %d (%d bytes): %s", channel, len(frame), frame.hex())
        await self._send_raw(frame)

    async def send_interpan_unicast(self, dst_ext: int, zcl: bytes) -> bool | None:
        """Send unicast; returns True if the NCP confirmed MAC ACK, None if unknown."""
        frame = build_unicast(self._ieee, self._pan_id, dst_ext, zcl, self._next_seq())
        LOGGER.debug("Touchlink: TX unicast to %016x (%d bytes): %s", dst_ext, len(frame), frame.hex())
        return await self._send_raw(frame)

    # rawTransmitCompleteHandler status codes that unambiguously mean the
    # frame did not reach the target.
    _TX_FAIL_STATUSES = {
        0x4C: "SL_STATUS_CCA_FAILURE",
        0x66: "EMBER_DELIVERY_FAILED",
        0x0C02: "SL_STATUS_ZIGBEE_DELIVERY_FAILED",
    }

    def _interpret_tx_status(self, raw: int | None) -> int | None:
        """Map the rawTransmitCompleteHandler status to a trusted SL status.

        All SL statuses fit in 16 bits. Some NCP firmware (seen on EZSP v19,
        NCP 9.1.1.0) reports the handler with a field layout bellows does not
        expect, so the status arrives as e.g. 0x01000000 (wire bytes
        00 00 00 01). Byte-swap such values and accept 0 as OK; anything else
        is treated as unknown (None) rather than as a delivery failure.
        """
        if raw is None:
            return None
        if raw <= 0xFFFF:
            return raw
        try:
            swapped = int.from_bytes(raw.to_bytes(4, "little"), "big")
        except OverflowError:
            return None
        if swapped == 0:
            return 0
        return None

    async def _send_raw(self, frame: bytes) -> bool | None:
        """Send a raw frame and wait for rawTransmitCompleteHandler.

        sendRawMessage* only queues the frame; the real transmission result
        (and, for unicast, whether the target ACKed at MAC level) arrives in
        rawTransmitCompleteHandler. Returns True when status OK, None when the
        NCP did not report completion or the status is not a valid SL status,
        raises EzspError on a known delivery failure.
        """
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[tuple[int | None, int | None] | None] | None = (
            loop.create_future() if self._tx_wait else None
        )
        if fut is not None:
            self._tx_waiters.append(fut)
        try:
            if self._version >= 8:
                result = await self._ezsp.sendRawMessageExtended(message=frame, priority=0, useCca=True)
            else:
                result = await self._ezsp.sendRawMessage(messageContents=frame)
        except BaseException:
            if fut is not None and fut in self._tx_waiters:
                self._tx_waiters.remove(fut)
            raise
        status = self._status(result)
        if status != 0:
            if fut is not None and fut in self._tx_waiters:
                self._tx_waiters.remove(fut)
            self._tx_failed += 1
            self._diag(f"raw send rejected, status=0x{status:02x} (frame {frame[:2].hex()})")
            raise EzspError(f"raw send failed, status=0x{status:02x}")
        self._send_ok += 1

        if fut is None:
            return None
        try:
            completed = await asyncio.wait_for(fut, self._tx_timeout)
        except (asyncio.TimeoutError, TimeoutError):
            if fut in self._tx_waiters:
                self._tx_waiters.remove(fut)
            self._tx_timeouts += 1
            if self._tx_timeouts >= 2:
                # Firmware does not report raw transmission completion; stop waiting.
                self._tx_wait = False
                self._diag("no rawTransmitCompleteHandler from NCP; delivery status unavailable")
            return None
        tx_status, raw_status = completed if completed is not None else (None, None)
        raw_text = f"0x{raw_status:08x}" if raw_status is not None else "none"
        unicast = frame[0] == 0x21
        if tx_status is None:
            self._diag(f"raw TX completion status unrecognized (raw={raw_text}, unicast={unicast}); delivery unknown")
            return None
        if tx_status == 0:
            self._tx_ok += 1
            return True
        self._tx_failed += 1
        name = self._TX_FAIL_STATUSES.get(tx_status, f"0x{tx_status:04x}")
        self._diag(f"raw TX not delivered, status={name} (raw={raw_text}, unicast={unicast})")
        raise EzspError(f"raw TX not delivered (status={name}); device did not acknowledge")

    def _on_raw_transmit_complete(self, args: tuple) -> None:
        # v<14: (status); v14+: (messageContents, status)
        raw_status = _to_int(args[-1]) if args else None
        contents = args[0] if len(args) > 1 else None
        try:
            contents_bytes = bytes(contents) if contents is not None else b""
        except Exception:  # noqa: BLE001
            contents_bytes = b""
        status = self._interpret_tx_status(raw_status)
        if self._tx_waiters or status not in (0, None):
            raw_text = f"0x{raw_status:08x}" if raw_status is not None else "none"
            self._diag(
                f"rawTransmitCompleteHandler: status={raw_text} -> {status}, "
                f"messageContents={contents_bytes.hex()}"
            )
        result = (status, raw_status)
        for fut in list(self._tx_waiters):
            if not fut.done():
                fut.set_result(result)
        self._tx_waiters.clear()

    def _on_callback(self, frame_name: str, args: tuple) -> None:
        if frame_name not in self._seen_callbacks:
            self._seen_callbacks.add(frame_name)
            LOGGER.debug("Touchlink: first callback seen: %s", frame_name)
            if frame_name in (
                "macFilterMatchMessageHandler",
                "macPassthroughMessageHandler",
                "incomingMessageHandler",
                "rawTransmitCompleteHandler",
            ):
                self._diag(f"callback {frame_name} seen")
        try:
            if frame_name == "macFilterMatchMessageHandler":
                self._on_mac_filter_match(args)
            elif frame_name == "incomingMessageHandler":
                self._on_incoming_message(args)
            elif frame_name == "macPassthroughMessageHandler":
                self._on_mac_passthrough(args)
            elif frame_name == "rawTransmitCompleteHandler":
                self._on_raw_transmit_complete(args)
        except Exception:  # noqa: BLE001
            LOGGER.exception("Touchlink: failed to process %s", frame_name)

    def _on_mac_filter_match(self, args: tuple) -> None:
        # v<14: (filterIndexMatch, legacyPassthroughType, lastHopLqi, lastHopRssi, messageContents)
        # v14+: (filterIndexMatch, legacyPassthroughType, packetInfo, messageContents)
        if self._version >= 14:
            packet_info = args[2] if len(args) > 2 else None
            rssi = _to_int(getattr(packet_info, "lastHopRssi", None)) or 0
            contents = args[-1]
        else:
            rssi = (_to_int(args[3]) or 0) if len(args) > 4 else 0
            contents = args[-1]
        contents = bytes(contents)
        parsed = parse_interpan(contents)
        if parsed is None:
            LOGGER.debug("Touchlink: ignoring non-ZLL InterPAN frame (%d bytes): %s", len(contents), contents.hex())
            return
        src_ext, zcl = parsed
        LOGGER.debug("Touchlink: RX from %016x ch %d rssi=%d: %s", src_ext, self._channel, rssi, zcl.hex())
        self._queue.put_nowait(ReceivedFrame(channel=self._channel, rssi=rssi, src_ext=src_ext, data=zcl))

    def _on_incoming_message(self, args: tuple) -> None:
        aps = args[1]
        if getattr(aps, "profileId", None) != ZLL_PROFILE_ID:
            return
        if self._version >= 14:
            src_ext, rssi, message = _to_int(args[3]), args[7], args[-1]
        else:
            src_ext, rssi, message = None, args[3], args[-1]
        LOGGER.debug("Touchlink: RX incomingMessageHandler src=%s rssi=%s: %s", src_ext, rssi, bytes(message).hex())
        self._queue.put_nowait(
            ReceivedFrame(
                channel=self._channel,
                rssi=_to_int(rssi) or 0,
                src_ext=src_ext,
                data=bytes(message),
            )
        )

    def _on_mac_passthrough(self, args: tuple) -> None:
        # v<14: (messageType, lastHopLqi, lastHopRssi, messageContents)
        # v14+: (messageType, packetInfo, messageContents)
        if self._version >= 14:
            packet_info = args[1] if len(args) > 1 else None
            rssi = _to_int(getattr(packet_info, "lastHopRssi", None)) or 0
        else:
            rssi = (_to_int(args[2]) or 0) if len(args) > 3 else 0
        contents = bytes(args[-1])
        parsed = parse_interpan(contents)
        if parsed is None:
            LOGGER.debug("Touchlink: ignoring passthrough frame (%d bytes): %s", len(contents), contents.hex())
            return
        src_ext, zcl = parsed
        LOGGER.debug("Touchlink: RX passthrough from %016x rssi=%d: %s", src_ext, rssi, zcl.hex())
        self._queue.put_nowait(ReceivedFrame(channel=self._channel, rssi=rssi, src_ext=src_ext, data=zcl))

    async def receive_interpan(self) -> ReceivedFrame:
        return await self._queue.get()
