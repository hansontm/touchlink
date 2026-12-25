"""High-level Touchlink scenarios built on a Transport.

Flow follows zigbee-herdsman's controller/touchlink.ts:
  scan: per channel send Scan Request broadcast (fresh transaction id),
        collect Scan Responses within timeout;
  identify: on the target's scan response, request its default indication;
  factory_reset: scan, identify, wait 2 s, Reset to Factory New unicast.
After a factory reset the device leaves its network and becomes factory-new,
so ZHA can pair it with normal commissioning.
"""

from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass

from .const import (
    SCAN_CHANNELS,
    SCAN_REQUEST_TOUCHLINK_INFO,
    SCAN_REQUEST_ZIGBEE_INFO,
    ZllCommand,
)
from .frames import (
    IdentifyRequest,
    ResetToFactoryNewRequest,
    ScanRequest,
    ScanResponse,
    ZclFrame,
    build_command,
)
from .mac import valid_target
from .transport import ColorResult, Transport


@dataclass(frozen=True)
class DiscoveredDevice:
    channel: int
    rssi: int
    src_ext: int
    response: ScanResponse


def new_transaction_id() -> int:
    return secrets.randbelow(0xFFFFFFFF) + 1


async def _scan_on_channel(
    transport: Transport, channel: int, transaction_id: int, timeout: float, *, target: int | None = None
) -> list[DiscoveredDevice]:
    tsn = 0  # herdsman sends TSN 0 for touchlink frames
    if channel not in SCAN_CHANNELS:
        raise ValueError("Touchlink channel must be 11–26")
    payload = ScanRequest(transaction_id, SCAN_REQUEST_ZIGBEE_INFO, SCAN_REQUEST_TOUCHLINK_INFO).encode()
    zcl = build_command(tsn, ZllCommand.SCAN_REQUEST, payload).encode()

    await transport.set_channel(channel)
    await transport.send_interpan_broadcast(channel, zcl)

    found: dict[int, DiscoveredDevice] = {}
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            break
        try:
            received = await asyncio.wait_for(transport.receive_interpan(), remaining)
        except (asyncio.TimeoutError, TimeoutError):
            break
        try:
            decoded = ZclFrame.decode(received.data)
        except ValueError:
            continue
        if received.channel != channel or decoded.command != ZllCommand.SCAN_RESPONSE:
            continue
        try:
            response = ScanResponse.decode(decoded.payload)
        except ValueError:
            continue
        if response.transaction_id != transaction_id:
            continue
        ext = received.src_ext
        if ext is None or not valid_target(ext) or ext in found or (target is not None and ext != target):
            continue
        found[ext] = DiscoveredDevice(channel=channel, rssi=received.rssi, src_ext=ext, response=response)
        if target is not None:
            break  # Don't wait out the discovery window before sending Identify.
    return list(found.values())


async def scan(
    transport: Transport,
    *,
    channels: tuple[int, ...] = SCAN_CHANNELS,
    timeout: float = 0.5,
    transaction_id: int | None = None,
) -> list[DiscoveredDevice]:
    devices: list[DiscoveredDevice] = []
    try:
        for channel in channels:
            tx = new_transaction_id() if transaction_id is None else transaction_id
            devices.extend(await _scan_on_channel(transport, channel, tx, timeout))
    finally:
        await transport.restore_channel()
    return devices


class ResetRefused(RuntimeError):
    """A precondition failed; no reset was sent."""


class ResetUnconfirmed(RuntimeError):
    """Reset was submitted, but its delivery is unknown. Do not auto-retry."""


async def identify(
    transport: Transport, src_ext: int, channel: int, *, transaction_id: int | None = None
) -> bool | None:
    if not valid_target(src_ext):
        raise ValueError("Invalid Identify target")
    if transaction_id is None:
        transaction_id = new_transaction_id()
    try:
        found = await _scan_on_channel(transport, channel, transaction_id, timeout=0.5, target=src_ext)
        if not found:
            raise RuntimeError(
                f"{src_ext:016x} не ответило на повторное сканирование канала {channel}. Identify не отправлен."
            )
        payload = IdentifyRequest(transaction_id).encode()
        zcl = build_command(0, ZllCommand.IDENTIFY_REQUEST, payload).encode()
        return await transport.send_interpan_unicast(src_ext, zcl)
    finally:
        await transport.restore_channel()


async def color_identify(
    transport: Transport, src_ext: int, channel: int, *, transaction_id: int | None = None
) -> ColorResult:
    """Send Color Control Move to Color after confirming the unknown target is present."""
    if not valid_target(src_ext) or channel not in SCAN_CHANNELS:
        raise ValueError("Invalid color identify target")
    if transaction_id is None:
        transaction_id = new_transaction_id()
    try:
        found = await _scan_on_channel(transport, channel, transaction_id, timeout=0.5, target=src_ext)
        if not found:
            raise RuntimeError(
                f"{src_ext:016x} не ответило на повторное сканирование канала {channel}. Цвет не изменён."
            )
        return await transport.send_color_unicast(src_ext, tsn=transaction_id & 0xFF)
    finally:
        await transport.restore_channel()


async def factory_reset(
    transport: Transport,
    src_ext: int,
    channel: int,
    *,
    transaction_id: int | None = None,
    identify_wait: float = 2.0,
) -> None:
    """Require a fresh response and confirmed Identify for this exact target."""
    if not valid_target(src_ext) or channel not in SCAN_CHANNELS:
        raise ResetRefused("Invalid device address or channel; reset not sent")
    if transaction_id is None:
        transaction_id = new_transaction_id()
    try:
        found = await _scan_on_channel(transport, channel, transaction_id, timeout=0.5)
        if not any(device.src_ext == src_ext for device in found):
            raise ResetRefused(
                f"{src_ext:016x} did not answer scan on channel {channel}; reset not sent"
            )
        zcl = build_command(0, ZllCommand.IDENTIFY_REQUEST, IdentifyRequest(transaction_id, 0xFFFF).encode()).encode()
        delivery = await transport.send_interpan_unicast(src_ext, zcl)
        if delivery is not True:
            raise ResetRefused(
                f"Identify delivery to {src_ext:016x} was not confirmed; reset not sent"
            )
        await asyncio.sleep(identify_wait)
        zcl = build_command(
            0, ZllCommand.RESET_TO_FACTORY_NEW_REQUEST, ResetToFactoryNewRequest(transaction_id).encode()
        ).encode()
        if await transport.send_interpan_unicast(src_ext, zcl) is not True:
            raise ResetUnconfirmed(
                f"Reset submitted to {src_ext:016x}, delivery unknown; check device before retrying"
            )
    finally:
        await transport.restore_channel()
