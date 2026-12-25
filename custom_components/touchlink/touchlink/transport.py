"""Transport abstraction over coordinator adapters (ezsp, fake)."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass

from .frames import move_to_red


@dataclass(frozen=True)
class ReceivedFrame:
    channel: int
    rssi: int
    src_ext: int | None
    data: bytes  # ZCL frame


@dataclass(frozen=True)
class ColorResult:
    delivery: bool | None
    zcl_status: int | None  # None: no matching Default Response; 0: SUCCESS


class Transport(ABC):
    """Sends/receives ZLL inter-PAN ZCL frames, handles channel switching."""

    @abstractmethod
    async def set_channel(self, channel: int) -> None: ...

    @abstractmethod
    async def restore_channel(self) -> None: ...

    @abstractmethod
    async def send_interpan_broadcast(self, channel: int, zcl: bytes) -> None: ...

    @abstractmethod
    async def send_interpan_unicast(self, dst_ext: int, zcl: bytes) -> bool | None:
        """Send unicast InterPAN; True if delivery confirmed (MAC ACK), None if unknown."""

    @abstractmethod
    async def send_color_unicast(self, dst_ext: int, *, tsn: int) -> ColorResult:
        """Request red on Color Control, never on the commissioning cluster."""

    @abstractmethod
    async def receive_interpan(self) -> ReceivedFrame:
        """Wait for the next received inter-PAN frame."""


class FakeTransport(Transport):
    """In-memory transport for tests and for the offline spike."""

    def __init__(self, responder=None, unicast_delivery=None):
        self.sent: list[tuple[str, int, bytes]] = []
        self.channel: int | None = None
        self.restored = 0
        # What send_interpan_unicast reports: None = unknown, True = ACK confirmed
        self.unicast_delivery = unicast_delivery
        self._inbox: asyncio.Queue[ReceivedFrame] = asyncio.Queue()
        self._responder = responder

    async def set_channel(self, channel: int) -> None:
        self.channel = channel

    async def restore_channel(self) -> None:
        self.restored += 1

    async def send_interpan_broadcast(self, channel: int, zcl: bytes) -> None:
        self.sent.append(("broadcast", channel, zcl))
        if self._responder is not None:
            for frame in self._responder("broadcast", channel, zcl) or ():
                await self._inbox.put(frame)

    async def send_interpan_unicast(self, dst_ext: int, zcl: bytes) -> bool | None:
        self.sent.append(("unicast", dst_ext, zcl))
        if self._responder is not None:
            for frame in self._responder("unicast", dst_ext, zcl) or ():
                await self._inbox.put(frame)
        return self.unicast_delivery

    async def send_color_unicast(self, dst_ext: int, *, tsn: int) -> ColorResult:
        self.sent.append(("color", dst_ext, move_to_red(tsn)))
        return ColorResult(self.unicast_delivery, None)

    async def receive_interpan(self) -> ReceivedFrame:
        return await self._inbox.get()

    def inject(self, frame: ReceivedFrame) -> None:
        self._inbox.put_nowait(frame)
