"""Device registry helpers and runtime data for the Crow IP Module integration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from homeassistant.helpers.device_registry import ChildDeviceInfo, DeviceInfo

from .const import (
    DOMAIN,
    IDENTIFIER_HUB,
    IDENTIFIER_ZONE,
    MANUFACTURER,
    MODEL_IP_MODULE,
    MODEL_IP_MODULE_ZONE,
)

if TYPE_CHECKING:
    from .pycrowipmodule import CrowIPAlarmPanel


@dataclass
class CrowRuntimeData:
    """Objects shared between a config entry and its entity platforms."""

    controller: CrowIPAlarmPanel
    #: Config entry id of the entry the runtime data belongs to. Used to scope
    #: entity registry lookups to this entry.
    entry_id: str | None = None
    #: Device registry id of the main panel. The zone device is a child of it.
    device_id: str | None = None
    #: Device registry id of the *Crow Alarm Sensors* child device.
    zone_device_id: str | None = None
    #: Firmware string reported to the device registry, e.g.
    #: ``"Ver 2.10.3628 2017 (Oct 20 09:48:43)"``.
    firmware: str | None = None


def configuration_url(host: str | None) -> str | None:
    """Return a valid device registry ``configuration_url`` for a host.

    Home Assistant validates that ``configuration_url`` is an ``http``/``https``
    URL that contains a host. A bare IP address is normalised, and anything
    unusable is dropped instead of raising ``ValueError`` while the device is
    being registered.
    """
    if not host:
        return None
    host = host.strip()
    if not host:
        return None
    url = host if "://" in host else f"http://{host}"
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    return url


def build_device_info(
    *,
    name: str,
    host: str | None = None,
    identifier: str = IDENTIFIER_HUB,
    model: str = MODEL_IP_MODULE,
    sw_version: str | None = None,
) -> DeviceInfo:
    """Build the ``DeviceInfo`` for one of the integration's main devices.

    Home Assistant 2026.11 turned ``DeviceInfo`` into a dataclass; dict-style
    construction and ``**device_info`` unpacking are deprecated in 2026.12.
    """
    info = DeviceInfo(
        identifiers={(DOMAIN, identifier)},
        name=name,
        manufacturer=MANUFACTURER,
        model=model,
    )
    if sw_version:
        info.sw_version = sw_version
    if url := configuration_url(host):
        info.configuration_url = url
    return info


def build_zone_device_info(
    *, name: str, parent_device_id: str | None
) -> ChildDeviceInfo | DeviceInfo:
    """Build the device info of the device all zone entities live on.

    A child device belongs to one physical product, so manufacturer, model and
    firmware stay on the parent. ``parent_device_id`` links the two in the
    registry and is a **required, keyword-only constructor argument** in Home
    Assistant 2026.12: building the child without it raises
    ``TypeError: ChildDeviceInfo.__init__() missing 1 required keyword-only
    argument``, and assigning the attribute afterwards is too late. That is what
    kept every zone entity from being added in 2.4.2.

    Without a parent id - the panel device could not be registered - the zone
    device falls back to a top-level device so the zone entities still exist; a
    later run converts it into the child in place, keeping its id.
    """
    if not parent_device_id:
        return build_device_info(
            name=name, identifier=IDENTIFIER_ZONE, model=MODEL_IP_MODULE_ZONE
        )
    return ChildDeviceInfo(
        identifiers={(DOMAIN, IDENTIFIER_ZONE)},
        name=name,
        parent_device_id=parent_device_id,
    )
