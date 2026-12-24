"""Touchlink integration for ZHA (EZSP / Sonoff-E).

UI: sidebar panel "Touchlink" (scan, identify, factory reset with confirmation).
Services: touchlink.scan, touchlink.identify, touchlink.factory_reset.
"""

from __future__ import annotations

import logging
from pathlib import Path

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

DOMAIN = "touchlink"
PANEL_URL = "touchlink"
_LOGGER = logging.getLogger(__name__)

DEVICE_SCHEMA = vol.Schema(
    {vol.Required("extended_address"): cv.string, vol.Required("channel"): cv.positive_int}
)


def _parse_ext(value: str) -> int:
    try:
        return int(str(value).replace("0x", "").replace(":", ""), 16)
    except ValueError as err:
        raise HomeAssistantError(f"Invalid extended_address: {value}") from err


def _make_transport(hass: HomeAssistant):
    from .touchlink.backends.ezsp import EzspTransport

    zha_data = hass.data.get("zha")
    gateway = getattr(zha_data, "gateway", None)
    if gateway is None and isinstance(zha_data, dict):
        gateway = zha_data.get("zha_gateway") or zha_data.get("gateway")
    if gateway is None:
        raise HomeAssistantError("ZHA gateway not found in hass.data['zha']")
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

    state = getattr(controller, "state", None)
    network = getattr(state, "network_info", None)
    ieee = int(getattr(network, "ieee", 0) or 0) if network is not None else 0
    pan_id = int(getattr(network, "pan_id", 0) or 0) if network is not None else 0
    channel = int(getattr(network, "channel", 0) or 0) if network is not None else 0
    if not ieee or not channel:
        raise HomeAssistantError(
            f"Could not read coordinator network info (ieee={ieee:#x}, channel={channel})"
        )
    return EzspTransport(ezsp, ieee=ieee, pan_id=pan_id, channel=channel)


async def async_do_scan(hass: HomeAssistant) -> dict:
    from .touchlink.scenarios import scan

    transport = _make_transport(hass)
    try:
        devices = await scan(transport, timeout=0.5)
    finally:
        transport.close()
    results = [
        {
            "extended_address": f"{d.src_ext:016x}",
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
    _LOGGER.warning("Touchlink scan: %s", results)
    return {"devices": results}


async def async_do_identify(hass: HomeAssistant, extended_address: str, channel: int) -> None:
    from .touchlink.scenarios import identify

    transport = _make_transport(hass)
    try:
        await identify(transport, _parse_ext(extended_address), int(channel))
    finally:
        transport.close()


async def async_do_factory_reset(hass: HomeAssistant, extended_address: str, channel: int) -> None:
    from .touchlink.scenarios import factory_reset

    transport = _make_transport(hass)
    try:
        await factory_reset(transport, _parse_ext(extended_address), int(channel))
    finally:
        transport.close()


async def _scan_service(hass: HomeAssistant, call: ServiceCall) -> dict:
    return await async_do_scan(hass)


async def _identify_service(hass: HomeAssistant, call: ServiceCall) -> None:
    await async_do_identify(hass, call.data["extended_address"], call.data["channel"])


async def _factory_reset_service(hass: HomeAssistant, call: ServiceCall) -> None:
    await async_do_factory_reset(hass, call.data["extended_address"], call.data["channel"])


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    hass.services.async_register(DOMAIN, "scan", _scan_service, schema=vol.Schema({}))
    hass.services.async_register(DOMAIN, "identify", _identify_service, schema=DEVICE_SCHEMA)
    hass.services.async_register(DOMAIN, "factory_reset", _factory_reset_service, schema=DEVICE_SCHEMA)

    from .websocket_api import async_register_websocket_api

    async_register_websocket_api(hass)

    from homeassistant.components import panel_custom
    from homeassistant.components.http import StaticPathConfig

    frontend_dir = Path(__file__).parent / "frontend"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(f"/{PANEL_URL}", str(frontend_dir), False)]
    )
    await panel_custom.async_register_panel(
        hass,
        webcomponent_name="touchlink-panel",
        frontend_url_path=PANEL_URL,
        sidebar_title="Touchlink",
        sidebar_icon="mdi:zigbee",
        module_url=f"/{PANEL_URL}/touchlink-panel.js",
        config={},
        require_admin=True,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return True
