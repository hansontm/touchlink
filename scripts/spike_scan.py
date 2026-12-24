"""Spike: run a Touchlink scan offline (--fake) or probe installed backends.

Usage:
    python scripts/spike_scan.py --fake          # offline demo
    python scripts/spike_scan.py                 # probe installed zigpy backends

On real hardware the scan is run from inside Home Assistant:
see custom_components/touchlink (services touchlink.scan / touchlink.factory_reset).
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "touchlink"))

from touchlink.const import ZllCommand
from touchlink.frames import ScanResponse, ZclFrame, build_command
from touchlink.scenarios import scan
from touchlink.transport import FakeTransport, ReceivedFrame

BACKENDS = {
    "zigpy-znp (Z-Stack)": "zigpy_znp",
    "bellows (EZSP)": "bellows",
    "zigpy-deconz": "zigpy_deconz",
}


async def run_fake() -> None:
    device_ext = 0x00158D0001234567

    def responder(kind, target, zcl):
        if kind != "broadcast" or target != 11:
            return ()
        frame = ZclFrame.decode(zcl)
        if frame.command != ZllCommand.SCAN_REQUEST:
            return ()
        tx = int.from_bytes(frame.payload[:4], "little")
        rsp = ScanResponse(
            transaction_id=tx, rssi_correction=20, zigbee_info=0, zll_info=0x11,
            key_bitmask=0x0004, response_id=1, extended_pan_id=b"\x00" * 8,
            network_update_id=0, logical_channel=11, pan_id=0, network_address=0,
            num_sub_devices=1, total_group_ids=0, endpoint_id=11,
            profile_id=0xC05E, device_id=0x0102, version=1, group_id_count=0,
        ).encode()
        reply = build_command(0, ZllCommand.SCAN_RESPONSE, rsp).encode()
        return [ReceivedFrame(channel=target, rssi=-50, src_ext=device_ext, data=reply)]

    devices = await scan(FakeTransport(responder=responder), timeout=0.05)
    for d in devices:
        print(f"found {d.src_ext:016x} channel={d.channel} rssi={d.rssi} "
              f"factory_new={d.response.factory_new} profile=0x{d.response.profile_id:04x}")


def probe() -> None:
    for name, module in BACKENDS.items():
        try:
            mod = importlib.import_module(module)
        except ImportError:
            print(f"[ ] {name}: not installed")
            continue
        extra = ""
        if module == "bellows":
            from bellows.ezsp.v8 import commands
            extra = " setLogicalAndRadioChannel=" + str("setLogicalAndRadioChannel" in commands.COMMANDS)
        print(f"[x] {name}: installed{extra}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fake", action="store_true", help="run offline demo")
    args = parser.parse_args()
    if args.fake:
        asyncio.run(run_fake())
    else:
        probe()


if __name__ == "__main__":
    main()
