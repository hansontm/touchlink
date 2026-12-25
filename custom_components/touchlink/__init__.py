"""Touchlink integration for ZHA (EZSP / Sonoff-E).

UI: sidebar panel "Touchlink" (scan, identify, factory reset with confirmation).
Services: touchlink.scan, touchlink.identify, touchlink.factory_reset.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from functools import partial
import logging
from pathlib import Path

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from .touchlink.const import COLOR_CONTROL_CLUSTER, MOVE_TO_COLOR, RED_X, RED_Y, TOUCHLINK_IDENTIFY_DURATION, ZHA_PROFILE_ID
from .touchlink.mac import parse_target, valid_target, zigpy_int as _to_int
from .touchlink.zha_devices import can_color_identify, devices_by_ieee, identify_cluster, identify_joined

DOMAIN = "touchlink"
PANEL_URL = "touchlink"
_LOGGER = logging.getLogger(__name__)

DEVICE_SCHEMA = vol.Schema(
    {vol.Required("extended_address"): cv.string, vol.Required("channel"): vol.All(cv.positive_int, vol.Range(min=11, max=26))}
)


def _parse_ext(value: str) -> int:
    try:
        return parse_target(value)
    except ValueError as err:
        raise HomeAssistantError(f"Invalid extended_address: {value}") from err


def _resolve_gateway(hass: HomeAssistant):
    """Find ZHA Gateway across HA versions.

    Current HA: hass.data["zha"] is HAZHAData with .gateway_proxy.gateway.
    Older HA: .gateway directly, or a dict with "zha_gateway".
    """
    zha_data = hass.data.get("zha")
    candidates = []
    if zha_data is not None:
        for attr in ("gateway_proxy", "gateway"):
            obj = getattr(zha_data, attr, None)
            if obj is not None:
                candidates.append(getattr(obj, "gateway", obj))
        if isinstance(zha_data, dict):
            for key in ("gateway_proxy", "gateway", "zha_gateway"):
                obj = zha_data.get(key)
                if obj is not None:
                    candidates.append(getattr(obj, "gateway", obj))
    for gw in candidates:
        if gw is not None:
            return gw
    raise HomeAssistantError(
        f"ZHA gateway not found in hass.data['zha'] (type={type(zha_data).__name__})"
    )


def _make_transport(hass: HomeAssistant):
    from .touchlink.backends.ezsp import EzspTransport

    gateway = _resolve_gateway(hass)
    controller = getattr(gateway, "application_controller", None) or getattr(
        gateway, "_application_controller", None
    )
    if controller is None:
        raise HomeAssistantError("ZHA application controller not found")
    ezsp = getattr(controller, "_ezsp", None) or getattr(controller, "ezsp", None)
    if ezsp is None:
        raise HomeAssistantError(
            f"Coordinator is not EZSP (application controller: {type(controller).__name__})"
        )

    gw_state = getattr(gateway, "state", None)
    network = getattr(gw_state, "network_info", None)
    if network is None:
        network = getattr(getattr(controller, "state", None), "network_info", None)
    ieee = _to_int(getattr(network, "ieee", None)) if network is not None else 0
    pan_id = _to_int(getattr(network, "pan_id", None)) if network is not None else 0
    channel = _to_int(getattr(network, "channel", None)) if network is not None else 0
    if not ieee:
        node_info = getattr(getattr(controller, "state", None), "node_info", None)
        ieee = _to_int(getattr(node_info, "ieee", None))
    if not valid_target(ieee) or not 11 <= channel <= 26:
        raise HomeAssistantError(
            f"Could not read coordinator network info (ieee={ieee:#x}, channel={channel}, "
            f"network_info={type(network).__name__})"
        )
    return EzspTransport(ezsp, ieee=ieee, pan_id=pan_id, channel=channel)


@asynccontextmanager
async def _radio_lock(hass: HomeAssistant):
    """Never queue a destructive request behind another Touchlink operation."""
    lock = hass.data.setdefault(DOMAIN, {}).setdefault("radio_lock", asyncio.Lock())
    if lock.locked():
        raise HomeAssistantError("Another Touchlink operation is already in progress")
    async with lock:
        yield


@asynccontextmanager
async def _radio(hass: HomeAssistant):
    async with _radio_lock(hass):
        transport = _make_transport(hass)
        try:
            yield transport
        except (RuntimeError, ValueError, TimeoutError) as err:
            _LOGGER.warning("Touchlink failed: %s | diag: %s", err, _collect_diag(transport))
            raise HomeAssistantError(str(err)) from err
        finally:
            transport.close()


async def async_do_scan(hass: HomeAssistant) -> dict:
    from .touchlink.scenarios import scan

    async with _radio(hass) as transport:
        devices = await scan(transport, timeout=0.5)
        diag = _collect_diag(transport)
    known = devices_by_ieee(_resolve_gateway(hass))
    results = [
        {
            "extended_address": f"{d.src_ext:016x}",
            "in_zha": d.src_ext in known,
            "channel": d.channel,
            "rssi": d.rssi,
            "factory_new": d.response.factory_new,
            "profile_id": d.response.profile_id,
            "device_id": d.response.device_id,
            "endpoint_id": d.response.endpoint_id,
        }
        for d in devices
    ]
    hass.data.setdefault(DOMAIN, {})["last_scan"] = results
    hass.bus.async_fire("touchlink_scan_result", {"devices": results})
    _LOGGER.warning("Touchlink scan: %s | diag: %s", results, diag)
    return {"devices": results, "diag": diag}


def _collect_diag(transport) -> list[str]:
    diag = list(getattr(transport, "diag", []))
    diag.append(f"frames accepted by NCP: {getattr(transport, '_send_ok', 0)}")
    if getattr(transport, "_tx_ok", 0) or getattr(transport, "_tx_failed", 0):
        diag.append(f"NCP tx OK: {transport._tx_ok}, tx failed: {transport._tx_failed}")
    return diag


async def async_do_identify(hass: HomeAssistant, extended_address: str, channel: int) -> dict:
    from .touchlink.scenarios import identify

    async with _radio(hass) as transport:
        delivery = await identify(transport, _parse_ext(extended_address), int(channel))
        diag = _collect_diag(transport)
        diag.append(
            f"Touchlink Identify: {extended_address}, ch={channel}, cluster=0x1000, "
            f"command=0x06, duration=0x{TOUCHLINK_IDENTIFY_DURATION:04X} (device default)"
        )
    _LOGGER.warning("Touchlink identify %s ch %s | diag: %s", extended_address, channel, diag)
    return {"ok": True, "delivery_confirmed": delivery is True, "diag": diag}


async def async_do_color_identify(hass: HomeAssistant, extended_address: str, channel: int) -> dict:
    from .touchlink.scenarios import color_identify

    ieee = _parse_ext(extended_address)
    if ieee in devices_by_ieee(_resolve_gateway(hass)):
        raise HomeAssistantError(f"Устройство {ieee:016x} уже известно ZHA. Обновите результаты поиска.")
    async with _radio(hass) as transport:
        result = await color_identify(transport, ieee, channel)
        diag = _collect_diag(transport)
        diag.append(
            f"Inter-PAN Move to Color (red): {ieee:016x}, ch={channel}, "
            f"profile=0x{ZHA_PROFILE_ID:04X}, cluster=0x{COLOR_CONTROL_CLUSTER:04X}, "
            f"command=0x{MOVE_TO_COLOR:02X}, x=0x{RED_X:04X}, y=0x{RED_Y:04X}, transition=0"
        )
        status = "no response" if result.zcl_status is None else f"status=0x{result.zcl_status:02X}"
        diag.append(f"Color Control ZCL Default Response: {status}")
    _LOGGER.warning("Touchlink color identify %s ch %s | diag: %s", extended_address, channel, diag)
    return {
        "ok": result.zcl_status in (None, 0),
        "delivery_confirmed": result.delivery is True,
        "zcl_status": result.zcl_status,
        "diag": diag,
    }


async def async_do_factory_reset(hass: HomeAssistant, extended_address: str, channel: int) -> dict:
    from .touchlink.scenarios import factory_reset

    async with _radio(hass) as transport:
        await factory_reset(transport, _parse_ext(extended_address), int(channel))
        diag = _collect_diag(transport)
    _LOGGER.warning("Touchlink factory reset %s ch %s | diag: %s", extended_address, channel, diag)
    return {"ok": True, "delivery_confirmed": True, "diag": diag}


async def async_list_zha_devices(hass: HomeAssistant) -> dict:
    """ZHA devices known to the coordinator: IEEE + network channel.

    Used for diagnostic Identify, not as authorization to reset.
    """
    gateway = _resolve_gateway(hass)
    channel = 0
    gw_state = getattr(gateway, "state", None)
    network = getattr(gw_state, "network_info", None)
    if network is None:
        controller = getattr(gateway, "application_controller", None) or getattr(
            gateway, "_application_controller", None
        )
        network = getattr(getattr(controller, "state", None), "network_info", None)
    if network is not None:
        channel = _to_int(getattr(network, "channel", None))

    devices = []
    for ext, dev in devices_by_ieee(gateway).items():
        color_identify = can_color_identify(dev)
        devices.append(
            {
                "extended_address": f"{ext:016x}",
                "can_identify": identify_cluster(dev) is not None or color_identify,
                "can_color_identify": color_identify,
                "name": getattr(dev, "name", None) or "",
                "model": getattr(dev, "model", None) or "",
                "manufacturer": getattr(dev, "manufacturer", None) or "",
                "channel": channel,
            }
        )
    devices.sort(key=lambda d: (d["model"], d["name"], d["extended_address"]))
    return {"devices": devices, "channel": channel}


async def async_identify_zha(hass: HomeAssistant, extended_address: str) -> dict:
    async with _radio_lock(hass):
        return await identify_joined(_resolve_gateway(hass), _parse_ext(extended_address))


async def _scan_service(hass: HomeAssistant, call: ServiceCall) -> None:
    await async_do_scan(hass)


async def _identify_service(hass: HomeAssistant, call: ServiceCall) -> None:
    await async_do_identify(hass, call.data["extended_address"], call.data["channel"])


async def _factory_reset_service(hass: HomeAssistant, call: ServiceCall) -> None:
    if not call.context.user_id:
        raise HomeAssistantError("Factory reset requires an explicit administrator request")
    await async_do_factory_reset(hass, call.data["extended_address"], call.data["channel"])


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    async_register_admin_service(hass, DOMAIN, "scan", partial(_scan_service, hass), schema=vol.Schema({}))
    async_register_admin_service(hass, DOMAIN, "identify", partial(_identify_service, hass), schema=DEVICE_SCHEMA)
    async_register_admin_service(
        hass, DOMAIN, "factory_reset", partial(_factory_reset_service, hass), schema=DEVICE_SCHEMA
    )

    from .websocket_api import async_register_websocket_api

    async_register_websocket_api(hass)

    from homeassistant.components import panel_custom
    from homeassistant.components.http import StaticPathConfig

    frontend_dir = Path(__file__).parent / "frontend"
    static_url = f"/{PANEL_URL}_static"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(static_url, str(frontend_dir), False)]
    )
    await panel_custom.async_register_panel(
        hass,
        webcomponent_name="touchlink-panel",
        frontend_url_path=PANEL_URL,
        sidebar_title="Touchlink",
        sidebar_icon="mdi:zigbee",
        module_url=f"{static_url}/touchlink-panel.js",
        config={},
        require_admin=True,
    )
    _LOGGER.warning("Touchlink panel registered at /%s", PANEL_URL)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return True
