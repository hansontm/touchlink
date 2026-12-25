"""Websocket API for the Touchlink panel."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import (
    async_do_color_identify,
    async_do_factory_reset,
    async_do_identify,
    async_do_scan,
    async_identify_zha,
    async_list_zha_devices,
)


@websocket_api.websocket_command({vol.Required("type"): "touchlink/scan"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan(hass: HomeAssistant, connection, msg) -> None:
    try:
        connection.send_result(msg["id"], await async_do_scan(hass))
    except Exception as err:  # noqa: BLE001
        connection.send_error(msg["id"], "touchlink_error", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "touchlink/identify",
        vol.Required("extended_address"): str,
        vol.Required("channel"): int,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_identify(hass: HomeAssistant, connection, msg) -> None:
    try:
        connection.send_result(
            msg["id"], await async_do_identify(hass, msg["extended_address"], msg["channel"])
        )
    except Exception as err:  # noqa: BLE001
        connection.send_error(msg["id"], "touchlink_error", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "touchlink/color_identify",
        vol.Required("extended_address"): str,
        vol.Required("channel"): int,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_color_identify(hass: HomeAssistant, connection, msg) -> None:
    try:
        connection.send_result(
            msg["id"],
            await async_do_color_identify(hass, msg["extended_address"], msg["channel"]),
        )
    except Exception as err:  # noqa: BLE001
        connection.send_error(msg["id"], "touchlink_error", str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "touchlink/factory_reset",
        vol.Required("extended_address"): str,
        vol.Required("channel"): int,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_factory_reset(hass: HomeAssistant, connection, msg) -> None:
    try:
        connection.send_result(
            msg["id"], await async_do_factory_reset(hass, msg["extended_address"], msg["channel"])
        )
    except Exception as err:  # noqa: BLE001
        connection.send_error(msg["id"], "touchlink_error", str(err))


@websocket_api.websocket_command(
    {vol.Required("type"): "touchlink/identify_zha", vol.Required("extended_address"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_identify_zha(hass: HomeAssistant, connection, msg) -> None:
    try:
        connection.send_result(msg["id"], await async_identify_zha(hass, msg["extended_address"]))
    except Exception as err:  # noqa: BLE001
        connection.send_error(msg["id"], "touchlink_error", str(err))


@websocket_api.websocket_command({vol.Required("type"): "touchlink/devices"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_devices(hass: HomeAssistant, connection, msg) -> None:
    try:
        connection.send_result(msg["id"], await async_list_zha_devices(hass))
    except Exception as err:  # noqa: BLE001
        connection.send_error(msg["id"], "touchlink_error", str(err))


def async_register_websocket_api(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_scan)
    websocket_api.async_register_command(hass, ws_identify)
    websocket_api.async_register_command(hass, ws_color_identify)
    websocket_api.async_register_command(hass, ws_identify_zha)
    websocket_api.async_register_command(hass, ws_factory_reset)
    websocket_api.async_register_command(hass, ws_devices)
