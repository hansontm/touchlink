"""High-level Touchlink scenarios built on a Transport.

Flow follows zigbee-herdsman's controller/touchlink.ts:
  scan: per channel send Scan Request broadcast (same transaction id),
        collect Scan Responses within timeout;
  identify: scan, then Identify Request (duration 0xFFFF) unicast to device;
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
from .transport import Transport


@dataclass(frozen=True)
class DiscoveredDevice:
    channel: int
    rssi: int
    src_ext: int
    response: ScanResponse


def new_transaction_id() -> int:
    return secrets.randbelow(0xFFFFFFFF) + 1


async def _scan_on_channel(
    transport: Transport, channel: int, transaction_id: int, timeout: float
) -> list[DiscoveredDevice]:
    tsn = 0  # herdsman sends TSN 0 for touchlink frames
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
        if decoded.command != ZllCommand.SCAN_RESPONSE:
            continue
        try:
            response = ScanResponse.decode(decoded.payload)
        except ValueError:
            continue
        if response.transaction_id != transaction_id:
            continue
        ext = received.src_ext
        if ext is None or ext in found:
            continue
        found[ext] = DiscoveredDevice(channel=channel, rssi=received.rssi, src_ext=ext, response=response)
    return list(found.values())


async def scan(
    transport: Transport,
    *,
    channels: tuple[int, ...] = SCAN_CHANNELS,
    timeout: float = 0.5,
    transaction_id: int | None = None,
) -> list[DiscoveredDevice]:
    if transaction_id is None:
        transaction_id = new_transaction_id()
    devices: list[DiscoveredDevice] = []
    try:
        for channel in channels:
            devices.extend(await _scan_on_channel(transport, channel, transaction_id, timeout))
    finally:
        await transport.restore_channel()
    return devices


class ResetRefused(RuntimeError):
    """Device did not answer scan on the given channel; reset not sent."""


async def identify(
    transport: Transport, src_ext: int, channel: int, *, transaction_id: int | None = None
) -> None:
    if transaction_id is None:
        transaction_id = new_transaction_id()
    try:
        await _scan_on_channel(transport, channel, transaction_id, timeout=0.5)
        payload = IdentifyRequest(transaction_id, 0xFFFF).encode()
        zcl = build_command(0, ZllCommand.IDENTIFY_REQUEST, payload).encode()
        await transport.send_interpan_unicast(src_ext, zcl)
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
    """Identify, wait, reset. Does not require a Scan Response.

    On recent EmberZNet firmware the NCP often does not pass Scan Responses to
    the host, but the device still hears the broadcast Scan Request and acts on
    unicast Identify/Reset. The unicast Identify is the real presence check:
    it needs a MAC ACK, which the NCP reports via rawTransmitCompleteHandler.
    Reset is refused only when neither a Scan Response arrived nor the unicast
    Identify was confirmed delivered.
    """
    if transaction_id is None:
        transaction_id = new_transaction_id()
    try:
        found = await _scan_on_channel(transport, channel, transaction_id, timeout=0.5)
        zcl = build_command(0, ZllCommand.IDENTIFY_REQUEST, IdentifyRequest(transaction_id, 0xFFFF).encode()).encode()
        delivery = await transport.send_interpan_unicast(src_ext, zcl)
        if not any(d.src_ext == src_ext for d in found) and delivery is not True:
            raise ResetRefused(
                f"{src_ext:016x} did not answer scan on channel {channel} and Identify was not "
                f"acknowledged; reset not sent"
            )
        await asyncio.sleep(identify_wait)
        zcl = build_command(
            0, ZllCommand.RESET_TO_FACTORY_NEW_REQUEST, ResetToFactoryNewRequest(transaction_id).encode()
        ).encode()
        await transport.send_interpan_unicast(src_ext, zcl)
    finally:
        await transport.restore_channel()
