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


def _to_int(value) -> int:
    """Convert zigpy EUI64 / PanId / uint-like objects or hex strings to int."""
    if value is None:
        return 0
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
    return int(str(value).replace(":", "").replace("0x", ""), 16)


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
    if not ieee or not channel:
        raise HomeAssistantError(
            f"Could not read coordinator network info (ieee={ieee:#x}, channel={channel}, "
            f"network_info={type(network).__name__})"
        )
    return EzspTransport(ezsp, ieee=ieee, pan_id=pan_id, channel=channel)


async def async_do_scan(hass: HomeAssistant) -> dict:
    from .touchlink.scenarios import scan

    transport = _make_transport(hass)
    try:
        devices = await scan(transport, timeout=0.5)
    finally:
        diag = list(getattr(transport, "diag", []))
        diag.append(f"frames sent: {getattr(transport, '_send_ok', 0)}")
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
    _LOGGER.warning("Touchlink scan: %s | diag: %s", results, diag)
    return {"devices": results, "diag": diag}


def _collect_diag(transport) -> list[str]:
    diag = list(getattr(transport, "diag", []))
    diag.append(f"frames sent: {getattr(transport, '_send_ok', 0)}")
    if getattr(transport, "_tx_ok", 0) or getattr(transport, "_tx_failed", 0):
        diag.append(f"tx confirmed: {transport._tx_ok}, tx failed: {transport._tx_failed}")
    return diag


async def async_do_identify(hass: HomeAssistant, extended_address: str, channel: int) -> dict:
    from .touchlink.scenarios import identify

    transport = _make_transport(hass)
    try:
        await identify(transport, _parse_ext(extended_address), int(channel))
    finally:
        diag = _collect_diag(transport)
        transport.close()
    _LOGGER.warning("Touchlink identify %s ch %s | diag: %s", extended_address, channel, diag)
    return {"ok": True, "diag": diag}


async def async_do_factory_reset(hass: HomeAssistant, extended_address: str, channel: int) -> dict:
    from .touchlink.scenarios import factory_reset

    transport = _make_transport(hass)
    try:
        await factory_reset(transport, _parse_ext(extended_address), int(channel))
    finally:
        diag = _collect_diag(transport)
        transport.close()
    _LOGGER.warning("Touchlink factory reset %s ch %s | diag: %s", extended_address, channel, diag)
    return {"ok": True, "diag": diag}


async def async_list_zha_devices(hass: HomeAssistant) -> dict:
    """ZHA devices known to the coordinator: IEEE + network channel.

    Used when Scan Responses do not reach the host: the user picks the device
    from the ZHA network and Touchlink commands are sent to its known IEEE.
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
    registry = getattr(gateway, "device_registry", None)
    raw_devices = getattr(registry, "devices", None) or {}
    for dev in raw_devices.values():
        ieee = getattr(dev, "ieee", None)
        if ieee is None:
            continue
        try:
            ext = _to_int(ieee)
        except (ValueError, TypeError):
            continue
        devices.append(
            {
                "extended_address": f"{ext:016x}",
                "name": getattr(dev, "name", None) or "",
                "model": getattr(dev, "model", None) or "",
                "manufacturer": getattr(dev, "manufacturer", None) or "",
                "channel": channel,
            }
        )
    devices.sort(key=lambda d: (d["model"], d["name"], d["extended_address"]))
    return {"devices": devices, "channel": channel}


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
