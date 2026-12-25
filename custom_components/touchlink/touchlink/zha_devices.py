"""Read the ZHA inventory and identify a joined device without switching channels."""

from __future__ import annotations

from collections.abc import Mapping

from zigpy.profiles import zha, zll
from zigpy.zcl.clusters.general import Identify
from zigpy.zcl.clusters.lighting import Color
from zigpy.zcl.foundation import Status

from .const import IDENTIFY_SECONDS, RED_X, RED_Y
from .mac import valid_target, zigpy_int

_LIGHT_ENDPOINTS = {
    (zha.PROFILE_ID, zha.DeviceType.ON_OFF_LIGHT),
    (zha.PROFILE_ID, zha.DeviceType.DIMMABLE_LIGHT),
    (zha.PROFILE_ID, zha.DeviceType.COLOR_DIMMABLE_LIGHT),
    (zha.PROFILE_ID, zha.DeviceType.COLOR_TEMPERATURE_LIGHT),
    (zha.PROFILE_ID, zha.DeviceType.EXTENDED_COLOR_LIGHT),
    (zll.PROFILE_ID, zll.DeviceType.ON_OFF_LIGHT),
    (zll.PROFILE_ID, zll.DeviceType.DIMMABLE_LIGHT),
    (zll.PROFILE_ID, zll.DeviceType.COLOR_LIGHT),
    (zll.PROFILE_ID, zll.DeviceType.COLOR_TEMPERATURE_LIGHT),
    (zll.PROFILE_ID, zll.DeviceType.EXTENDED_COLOR_LIGHT),
}

_COLOR_IDENTIFY_MODELS = {
    ("haipaitech", "vivi zlight"),
    ("lifecontrol", "vivi zlight"),
}


def devices_by_ieee(gateway) -> dict[int, object]:
    """Prefer ZHA wrappers, with older registry and zigpy controller fallbacks."""
    controller = getattr(gateway, "application_controller", None) or getattr(gateway, "_application_controller", None)
    registry = getattr(gateway, "device_registry", None)
    node = getattr(getattr(controller, "state", None), "node_info", None)
    coordinator = zigpy_int(getattr(node, "ieee", None))
    devices = {}
    for source in (gateway, registry, controller):
        entries = getattr(source, "devices", None)
        if not isinstance(entries, Mapping):
            continue
        for device in entries.values():
            try:
                ieee = zigpy_int(getattr(device, "ieee", None))
            except (AttributeError, TypeError, ValueError):
                continue
            if not valid_target(ieee) or ieee == coordinator or getattr(device, "is_active_coordinator", False):
                continue
            devices.setdefault(ieee, device)
    return devices


def identify_cluster(device):
    """Use the first server cluster, never the client cluster or ZDO endpoint."""
    cluster = getattr(device, "identify_cluster", None)
    if cluster is not None:
        return cluster
    raw = getattr(device, "zigpy_device", None) or getattr(device, "_zigpy_device", device)
    for ep_id, endpoint in getattr(raw, "endpoints", {}).items():
        if ep_id == 0:
            continue
        ep = getattr(endpoint, "zigpy_endpoint", endpoint)
        cluster = getattr(ep, "in_clusters", {}).get(0x0003)
        if cluster is not None:
            return cluster
    return None


def color_cluster(device):
    """Return a server Color Control cluster from a non-ZDO endpoint."""
    for attr in ("color_control_cluster", "color_cluster"):
        cluster = getattr(device, attr, None)
        if cluster is not None:
            return cluster
    raw = getattr(device, "zigpy_device", None) or getattr(device, "_zigpy_device", device)
    for ep_id, endpoint in getattr(raw, "endpoints", {}).items():
        if ep_id == 0:
            continue
        ep = getattr(endpoint, "zigpy_endpoint", endpoint)
        cluster = getattr(ep, "in_clusters", {}).get(Color.cluster_id)
        if cluster is not None:
            return cluster
    return None


def _uses_color_identify(device) -> bool:
    manufacturer = str(getattr(device, "manufacturer", "") or "").strip().casefold()
    model = str(getattr(device, "model", "") or "").strip().casefold()
    return (manufacturer, model) in _COLOR_IDENTIFY_MODELS


def can_color_identify(device) -> bool:
    """Whether this known color lamp has the cluster needed for identification."""
    return _uses_color_identify(device) and color_cluster(device) is not None


def _response_status(response):
    status = getattr(response, "status", None)
    if status is None and isinstance(response, (list, tuple)) and len(response) == 2:
        return response[1]
    return status


async def identify_joined(gateway, ieee: int) -> dict:
    device = devices_by_ieee(gateway).get(ieee)
    if device is None:
        raise ValueError(f"Адрес {ieee:016x} не найден в ZHA. Обновите список устройств.")
    if _uses_color_identify(device):
        cluster = color_cluster(device)
        if cluster is None:
            raise ValueError(f"Устройство {ieee:016x} не объявило сервер Color Control (0x0300).")
        command = "Move to Color (red)"
        try:
            response = await cluster.move_to_color(
                color_x=RED_X,
                color_y=RED_Y,
                transition_time=0,
            )
        except TimeoutError as err:
            raise RuntimeError(f"Нет ответа ZHA на {command} от {ieee:016x}.") from err
        status = _response_status(response)
        if status is not None and status != Status.SUCCESS:
            raise RuntimeError(f"ZHA: {ieee:016x} отклонило {command}: {status}")
        return {
            "zcl_confirmed": status == Status.SUCCESS,
            "command": command,
            "diag": [
                f"ZHA Color Identify: {ieee:016x}, cluster=0x0300, "
                f"endpoint={getattr(getattr(cluster, 'endpoint', None), 'endpoint_id', None)}",
                f"{command}: command=0x07, x=0x{RED_X:04X}, y=0x{RED_Y:04X}, transition=0, status={status}",
            ],
        }
    cluster = identify_cluster(device)
    if cluster is None:
        raise ValueError(f"Устройство {ieee:016x} не объявило сервер Identify (0x0003).")
    ep = getattr(cluster, "endpoint", None)
    profile = getattr(ep, "profile_id", None)
    device_type = getattr(ep, "device_type", None)
    diag = [
        f"ZHA Identify: {ieee:016x}, cluster=0x0003, endpoint={getattr(ep, 'endpoint_id', None)}, "
        f"profile={profile}, device_type={device_type}"
    ]
    blink = (profile, device_type) in _LIGHT_ENDPOINTS and callable(getattr(cluster, "trigger_effect", None))
    try:
        if blink:
            command = "Trigger Effect (Blink)"
            response = await cluster.trigger_effect(
                effect_id=Identify.EffectIdentifier.Blink, effect_variant=Identify.EffectVariant.Default
            )
            status = _response_status(response)
            diag.append(f"{command}: command=0x40, status={status}")
        # Trigger Effect is optional. Never repeat a successful or ambiguous request.
        if not blink or status == Status.UNSUP_CLUSTER_COMMAND:
            command = "Identify"
            response = await cluster.identify(identify_time=IDENTIFY_SECONDS)
            status = _response_status(response)
            diag.append(f"{command}: command=0x00, duration={IDENTIFY_SECONDS}s, status={status}")
    except TimeoutError as err:
        raise RuntimeError(f"Нет ответа ZHA на {command} от {ieee:016x}.") from err
    if status is not None and status != Status.SUCCESS:
        raise RuntimeError(f"ZHA: {ieee:016x} отклонило {command}: {status}")
    return {"zcl_confirmed": status == Status.SUCCESS, "command": command, "diag": diag}