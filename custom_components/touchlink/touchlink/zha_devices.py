"""Read the ZHA inventory and identify a joined device without switching channels."""

from __future__ import annotations

from collections.abc import Mapping

from .const import IDENTIFY_SECONDS
from .mac import valid_target, zigpy_int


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


async def identify_joined(gateway, ieee: int) -> dict:
    device = devices_by_ieee(gateway).get(ieee)
    if device is None:
        raise ValueError(f"Адрес {ieee:016x} не найден в ZHA. Обновите список устройств.")
    cluster = identify_cluster(device)
    if cluster is None:
        raise ValueError(f"Устройство {ieee:016x} не объявило сервер Identify (0x0003).")
    try:
        response = await cluster.identify(identify_time=IDENTIFY_SECONDS)
    except TimeoutError as err:
        raise RuntimeError(f"Нет ответа ZHA на Identify от {ieee:016x}.") from err
    status = getattr(response, "status", None)
    if status is None and isinstance(response, (list, tuple)) and len(response) == 2:
        status = response[1]
    if status is not None and status != 0:
        raise RuntimeError(f"ZHA: {ieee:016x} отклонило Identify: {status}")
    return {
        "zcl_confirmed": status == 0,
        "diag": [f"ZHA Identify: {ieee:016x}, cluster=0x0003, duration={IDENTIFY_SECONDS}s, status={status}"],
    }