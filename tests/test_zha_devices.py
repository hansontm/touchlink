import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

from zigpy.endpoint import Endpoint
from zigpy.profiles import zha, zll
from zigpy.types import EUI64
from zigpy.zcl import foundation
from zigpy.zcl.clusters.general import Identify

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "touchlink"))

from touchlink.zha_devices import devices_by_ieee, identify_cluster, identify_joined

IEEE = 0x00124B000A9DC56C


class TestZhaDevices(unittest.IsolatedAsyncioTestCase):
    def test_inventory_normalizes_and_deduplicates_ieee(self):
        address = EUI64.convert("00:12:4b:00:0a:9d:c5:6c")
        lamp = NS(ieee=address)
        old = NS(ieee=IEEE + 1)
        raw = NS(ieee=IEEE + 2)
        controller = NS(
            state=NS(node_info=NS(ieee=42)),
            devices={42: NS(ieee=42), address: NS(ieee=str(address)), raw.ieee: raw},
        )
        gateway = NS(
            devices={address: lamp, 0: NS(ieee=0), 1: NS(ieee="invalid"), 2: NS()},
            application_controller=controller,
            device_registry=NS(devices={old.ieee: old}),
        )
        self.assertEqual(devices_by_ieee(gateway), {IEEE: lamp, old.ieee: old, raw.ieee: raw})
        self.assertEqual(devices_by_ieee(NS()), {})

    async def test_identify_uses_zigpy_server_cluster(self):
        ep = Endpoint(MagicMock(), 11)
        ep.device.get_sequence.return_value = 17
        response = foundation.GENERAL_COMMANDS[foundation.GeneralCommand.Default_Response].schema
        ep.request = AsyncMock(return_value=response(command_id=0, status=foundation.Status.SUCCESS))
        ep.add_input_cluster(Identify.cluster_id)
        device = NS(ieee=IEEE, endpoints={0: NS(), 1: NS(out_clusters={3: NS()}), 11: ep})
        gateway = NS(application_controller=NS(devices={IEEE: device}))
        self.assertTrue((await identify_joined(gateway, IEEE))["zcl_confirmed"])
        ep.request.assert_awaited_once()
        args = ep.request.await_args.kwargs
        self.assertEqual(args["cluster"], 0x0003)
        self.assertEqual(args["data"], bytes.fromhex("01 11 00 05 00"))

    async def test_light_uses_trigger_effect_blink(self):
        ep = Endpoint(MagicMock(), 11)
        ep.profile_id = zha.PROFILE_ID
        ep.device_type = zha.DeviceType.ON_OFF_LIGHT
        ep.device.get_sequence.return_value = 18
        response = foundation.GENERAL_COMMANDS[foundation.GeneralCommand.Default_Response].schema
        ep.request = AsyncMock(return_value=response(command_id=0x40, status=foundation.Status.SUCCESS))
        ep.add_input_cluster(Identify.cluster_id)
        device = NS(ieee=IEEE, endpoints={11: ep})
        gateway = NS(application_controller=NS(devices={IEEE: device}))

        result = await identify_joined(gateway, IEEE)

        self.assertTrue(result["zcl_confirmed"])
        self.assertEqual(result["command"], "Trigger Effect (Blink)")
        ep.request.assert_awaited_once()
        args = ep.request.await_args.kwargs
        self.assertEqual(args["cluster"], 0x0003)
        self.assertEqual(args["data"], bytes.fromhex("01 12 40 00 00"))

    async def test_zll_light_falls_back_only_on_unsupported_effect(self):
        cluster = NS(
            endpoint=NS(profile_id=zll.PROFILE_ID, device_type=zll.DeviceType.COLOR_LIGHT),
            trigger_effect=AsyncMock(return_value=(0x40, foundation.Status.UNSUP_CLUSTER_COMMAND)),
            identify=AsyncMock(return_value=NS(status=foundation.Status.SUCCESS)),
        )
        gateway = NS(devices={IEEE: NS(ieee=IEEE, identify_cluster=cluster)})
        result = await identify_joined(gateway, IEEE)
        cluster.trigger_effect.assert_awaited_once()
        cluster.identify.assert_awaited_once_with(identify_time=5)
        self.assertTrue(result["zcl_confirmed"])
        self.assertEqual(result["command"], "Identify")
        self.assertIn("command=0x40", result["diag"][1])
        self.assertIn("command=0x00", result["diag"][2])

        cluster.identify.reset_mock()
        cluster.trigger_effect.return_value = None
        self.assertFalse((await identify_joined(gateway, IEEE))["zcl_confirmed"])
        cluster.trigger_effect.side_effect = TimeoutError
        with self.assertRaisesRegex(RuntimeError, "Нет ответа ZHA на Trigger Effect"):
            await identify_joined(gateway, IEEE)
        cluster.identify.assert_not_awaited()

    async def test_zha_rejection_and_unknown_response(self):
        cluster = NS(identify=AsyncMock(return_value=NS(status=foundation.Status.FAILURE)))
        gateway = NS(devices={IEEE: NS(ieee=IEEE, identify_cluster=cluster)})
        with self.assertRaisesRegex(RuntimeError, "отклонило"):
            await identify_joined(gateway, IEEE)
        cluster.identify.return_value = None
        self.assertFalse((await identify_joined(gateway, IEEE))["zcl_confirmed"])
        cluster.identify.side_effect = TimeoutError
        with self.assertRaisesRegex(RuntimeError, "Нет ответа"):
            await identify_joined(gateway, IEEE)

    async def test_no_commands_to_coordinator_unknown_or_client_only(self):
        coord = NS(ieee=42, is_active_coordinator=True)
        device = NS(ieee=IEEE, endpoints={1: NS(out_clusters={3: NS()})})
        gateway = NS(devices={42: coord, IEEE: device})
        self.assertIsNone(identify_cluster(device))
        for address in (42, IEEE, IEEE + 1):
            with self.assertRaises(ValueError):
                await identify_joined(gateway, address)