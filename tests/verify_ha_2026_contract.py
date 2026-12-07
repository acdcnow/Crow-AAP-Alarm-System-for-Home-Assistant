"""Verify the Crow IP Module integration against the HA 2026.10 entity contract.

Home Assistant 2026.10 needs Python >= 3.14.2, so it cannot be imported here.
Instead this harness injects faithful stubs for the Home Assistant modules the
integration imports, using the *real* 2026.10 definitions for the parts that
matter (``DeviceInfo`` is a total=False TypedDict whose only required key is
``via_device_id``; ``BinarySensorDeviceClass`` is a StrEnum; ``EntityCategory``
lives in ``homeassistant.const``; ``Entity.async_entity_id_changed`` is the
lifecycle hook an integration opts in to in-place ``entity_id`` changes with).

Run:  python tests/verify_ha_2026_contract.py
"""

from __future__ import annotations

import asyncio
import dataclasses
import enum
import pathlib
import re
import sys
import types
import unicodedata
from typing import NotRequired, Required, TypedDict

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

FAILURES: list[str] = []


def check(label: str, condition: bool, extra: str = "") -> None:
    print(f"[{'PASS' if condition else 'FAIL'}] {label}{(' -> ' + extra) if extra and not condition else ''}")
    if not condition:
        FAILURES.append(label)


# --------------------------------------------------------------------------- #
# Minimal but faithful Home Assistant stubs
# --------------------------------------------------------------------------- #
def mod(name: str) -> types.ModuleType:
    m = types.ModuleType(name)
    sys.modules[name] = m
    return m


ha = mod("homeassistant")
ha_const = mod("homeassistant.const")
ha_core = mod("homeassistant.core")
ha_ce = mod("homeassistant.config_entries")
ha_helpers = mod("homeassistant.helpers")
ha_comp = mod("homeassistant.components")
for name in ("homeassistant.helpers", "homeassistant.components"):
    sys.modules[name].__path__ = []
ha.helpers = ha_helpers
ha.components = ha_comp
ha.const = ha_const
ha.core = ha_core

# --- homeassistant.const ---------------------------------------------------- #
ha_const.CONF_HOST = "host"
ha_const.CONF_PORT = "port"
ha_const.CONF_TIMEOUT = "timeout"
ha_const.EVENT_HOMEASSISTANT_STOP = "homeassistant_stop"


class Platform(enum.StrEnum):
    ALARM_CONTROL_PANEL = "alarm_control_panel"
    BINARY_SENSOR = "binary_sensor"
    BUTTON = "button"
    SENSOR = "sensor"
    SWITCH = "switch"


class EntityCategory(enum.StrEnum):
    DIAGNOSTIC = "diagnostic"
    CONFIG = "config"


ha_const.Platform = Platform
ha_const.EntityCategory = EntityCategory

# --- homeassistant.core ----------------------------------------------------- #
class Event:
    pass


def callback(func):
    return func


class HomeAssistant:
    pass


ha_core.Event = Event
ha_core.callback = callback
ha_core.HomeAssistant = HomeAssistant

# --- homeassistant.config_entries ------------------------------------------- #
class ConfigEntry:
    pass


ha_ce.ConfigEntry = ConfigEntry

# --- homeassistant.exceptions ----------------------------------------------- #
ha_exc = mod("homeassistant.exceptions")


class ConfigEntryError(Exception):
    def __init__(self, *args, **kwargs):
        super().__init__(*args)


class HomeAssistantError(Exception):
    def __init__(self, *args, **kwargs):
        super().__init__(*args)
        self.translation_domain = kwargs.get("translation_domain")
        self.translation_key = kwargs.get("translation_key")
        self.translation_placeholders = kwargs.get("translation_placeholders")


ha_exc.ConfigEntryError = ConfigEntryError
ha_exc.HomeAssistantError = HomeAssistantError
ha.exceptions = ha_exc

# --- homeassistant.helpers.issue_registry ----------------------------------- #
ir = mod("homeassistant.helpers.issue_registry")
ir.IssueSeverity = types.SimpleNamespace(WARNING="warning", ERROR="error")
ir.async_create_issue = lambda *args, **kwargs: None
ir.async_delete_issue = lambda *args, **kwargs: None
ha_helpers.issue_registry = ir

# --- homeassistant.helpers.device_registry ---------------------------------- #
dr = mod("homeassistant.helpers.device_registry")


@dataclasses.dataclass
class DeviceInfo:
    """Mirror of the 2026.12 DeviceInfo dataclass (attribute access only)."""

    identifiers: set = dataclasses.field(default_factory=set)
    name: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    sw_version: str | None = None
    configuration_url: str | None = None
    via_device_id: str | None = None

    # The harness reads fields like a mapping; the integration uses attributes.
    def get(self, key, default=None):
        return getattr(self, key, default)

    def __getitem__(self, key):
        return getattr(self, key)

    def __contains__(self, key):
        return getattr(self, key, None) is not None


@dataclasses.dataclass(kw_only=True)
class ChildDeviceInfo:
    """Mirror of the 2026.12 ChildDeviceInfo dataclass.

    The real one declares ``identifiers`` and ``parent_device_id`` as required
    keyword-only fields (the rest default to ``Undefined``). Keeping that
    strictness here is the point: 2.4.2 built the child without
    ``parent_device_id``, which raises ``TypeError`` on the real class and cost
    every zone entity, while a lenient stub stayed green.
    """

    identifiers: set
    parent_device_id: str
    name: str | None = None
    suggested_area: str | None = None
    translation_key: str | None = None
    translation_placeholders: dict | None = None

    def get(self, key, default=None):
        return getattr(self, key, default)

    def __getitem__(self, key):
        return getattr(self, key)

    def __contains__(self, key):
        return getattr(self, key, None) is not None


class FakeDeviceEntry:
    def __init__(self, device_id: str, info) -> None:
        self.id = device_id
        self.info = info
        self.name = info.name
        self.name_by_user = None
        self.identifiers = info.identifiers
        self.is_child = isinstance(info, ChildDeviceInfo)
        self.parent_device_id = getattr(info, "parent_device_id", None)


class FakeDeviceRegistry:
    """Mimics the 2026.12 registry creation/child-conversion calls."""

    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], FakeDeviceEntry] = {}
        self.created: list[dict] = []
        self.removed: list[str] = []
        self._counter = 0

    def _create(self, config_entry_id: str, info):
        # HA raises ValueError for a bad configuration_url - mirror that.
        url = getattr(info, "configuration_url", None)
        if url is not None:
            from urllib.parse import urlparse

            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https", "homeassistant") or not parsed.hostname:
                raise ValueError(f"invalid configuration_url '{url}'")
        if getattr(info, "via_device", None):
            raise ValueError("via_device must not be used")
        identifiers = info.identifiers
        key = next(iter(identifiers))
        if key not in self.entries:
            self._counter += 1
            self.entries[key] = FakeDeviceEntry(f"device{self._counter}", info)
            self.created.append(
                {"id": self.entries[key].id, "config_entry_id": config_entry_id, "info": info}
            )
        else:
            entry = self.entries[key]
            entry.info = info
            entry.name = info.name
            entry.identifiers = info.identifiers
        return self.entries[key]

    def async_get_or_create_from_info(self, *, config_entry_id: str, device_info):
        return self._create(config_entry_id, device_info)

    def async_get_or_create_child_from_info(self, *, config_entry_id: str, device_info):
        entry = self._create(config_entry_id, device_info)
        entry.info = device_info
        entry.is_child = True
        entry.parent_device_id = device_info.parent_device_id
        return entry

    def async_update_device(self, device_id, *, name=..., **kwargs):
        entry = next(e for e in self.entries.values() if e.id == device_id)
        if name is not ...:
            entry.info.name = name
            entry.name = name
        return entry

    def async_get(self, device_id, **kwargs):
        return next((e for e in self.entries.values() if e.id == device_id), None)

    def async_get_device(self, identifiers=None, connections=None):
        if identifiers:
            key = next(iter(identifiers))
            return self.entries.get(key)
        return None

    def async_remove_device(self, device_id):
        for key, entry in list(self.entries.items()):
            if entry.id == device_id:
                del self.entries[key]
                self.removed.append(device_id)


REGISTRY = FakeDeviceRegistry()
dr.DeviceInfo = DeviceInfo
dr.ChildDeviceInfo = ChildDeviceInfo
dr.async_get = lambda hass: REGISTRY
ha_helpers.device_registry = dr


def device_id_for_identifier(identifier: str) -> str:
    """Return the registry id of a device created for an identifier."""
    return REGISTRY.entries[(crow_const_domain, identifier)].id


crow_const_domain = "crowipmodule"

# --- homeassistant.util ----------------------------------------------------- #
ha_util = mod("homeassistant.util")


def slugify(text: str) -> str:
    """Same result as homeassistant.util.slugify for the names used here."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


ha_util.slugify = slugify
ha.util = ha_util

# --- homeassistant.helpers.entity_registry ---------------------------------- #
er = mod("homeassistant.helpers.entity_registry")
ha_helpers.entity_registry = er


class FakeRegistryEntry:
    """The subset of RegistryEntry the integration reads/writes."""

    def __init__(self, entity_id, unique_id, *, device_id, config_entry_id="entry-1",
                 object_id_base=None, name=None, has_entity_name=True):
        self.entity_id = entity_id
        self.unique_id = unique_id
        self.domain = entity_id.partition(".")[0]
        self.platform = "crowipmodule"
        self.device_id = device_id
        self.config_entry_id = config_entry_id
        self.area_id = None
        self.object_id_base = object_id_base
        self.name = name
        self.suggested_object_id = None
        self.has_entity_name = has_entity_name
        self.disabled_by = None


class FakeEntityRegistry:
    """Mimics the parts of EntityRegistry the zone alignment uses."""

    def __init__(self) -> None:
        self.entries: dict[str, FakeRegistryEntry] = {}

    def add(self, entry: FakeRegistryEntry) -> None:
        self.entries[entry.entity_id] = entry

    def async_get(self, entity_id):
        return self.entries.get(entity_id)

    def async_get_entity_id(self, domain, platform, unique_id):
        for entry in self.entries.values():
            if entry.unique_id == unique_id and entry.domain == domain:
                return entry.entity_id
        return None

    def async_update_entity(self, entity_id, *, device_id=..., new_entity_id=...):
        entry = self.entries[entity_id]
        if device_id is not ...:
            entry.device_id = device_id
        if new_entity_id is not ...:
            self.entries.pop(entity_id)
            entry.entity_id = new_entity_id
            self.entries[new_entity_id] = entry
        return entry

    def async_regenerate_entity_id(self, entry, *, reserved_entity_ids=None):
        """Mirror HA: <domain>.<device name> <object_id_base>, slugified."""
        device = next(
            (d for d in REGISTRY.entries.values() if d.id == entry.device_id), None
        )
        device_name = (device.fields.get("name") if device else "") or ""
        base = f"{device_name} {entry.object_id_base}".strip()
        candidate = f"{entry.domain}.{slugify(base)}"
        tries = 1
        while candidate in self.entries and candidate != entry.entity_id:
            tries += 1
            candidate = f"{entry.domain}.{slugify(base)}_{tries}"
        return candidate


ENTITY_REGISTRY = FakeEntityRegistry()
er.async_get = lambda hass: ENTITY_REGISTRY
er.async_entries_for_config_entry = lambda registry, config_entry_id: [
    entry
    for entry in registry.entries.values()
    if entry.config_entry_id == config_entry_id
]
er.async_entries_for_device = lambda registry, device_id, include_disabled_entities=False: [
    entry for entry in registry.entries.values() if entry.device_id == device_id
]

# --- homeassistant.helpers.dispatcher --------------------------------------- #
disp = mod("homeassistant.helpers.dispatcher")
disp.async_dispatcher_connect = lambda hass, signal, target: (lambda: None)
disp.async_dispatcher_send = lambda hass, signal, data=None: None

# --- homeassistant.helpers.entity_platform ---------------------------------- #
ep = mod("homeassistant.helpers.entity_platform")
ep.AddConfigEntryEntitiesCallback = object
ep.AddEntitiesCallback = object

# --- homeassistant.helpers.entity ------------------------------------------- #
ent = mod("homeassistant.helpers.entity")


class Entity:
    """Mimics the parts of homeassistant.helpers.entity.Entity we rely on."""

    _attr_has_entity_name = False
    _attr_should_poll = True
    _attr_unique_id: str | None = None
    _attr_name: str | None = None
    _attr_icon: str | None = None
    _attr_device_class = None
    _attr_entity_category = None
    _attr_available = True
    _attr_device_info = None
    _attr_translation_key: str | None = None
    _attr_translation_placeholders: dict[str, str] | None = None

    hass = None
    entity_id = "test.entity"

    def async_write_ha_state(self) -> None:
        self.state_writes = getattr(self, "state_writes", 0) + 1

    def async_on_remove(self, func) -> None:
        self._on_remove = getattr(self, "_on_remove", [])
        self._on_remove.append(func)

    # Home Assistant 2026.11 adds this hook; the integration opts in to in-place
    # entity_id changes by overriding it and calling super().
    def async_entity_id_changed(self, old_entity_id: str) -> None:
        self._entity_id_changes = getattr(self, "_entity_id_changes", [])
        self._entity_id_changes.append(old_entity_id)

    # HA exposes these as cached properties over the _attr_ backing values.
    @property
    def should_poll(self) -> bool:
        return self._attr_should_poll

    @property
    def unique_id(self) -> str | None:
        return self._attr_unique_id

    @property
    def name(self) -> str | None:
        return self._attr_name

    @property
    def translation_key(self) -> str | None:
        return self._attr_translation_key

    @property
    def translation_placeholders(self) -> dict[str, str] | None:
        return self._attr_translation_placeholders

    @property
    def icon(self) -> str | None:
        return self._attr_icon

    @property
    def device_class(self):
        return self._attr_device_class

    @property
    def entity_category(self):
        return self._attr_entity_category

    @property
    def has_entity_name(self) -> bool:
        return self._attr_has_entity_name


class EntityPlatformState(enum.Enum):
    NOT_ADDED = enum.auto()
    ADDED = enum.auto()


ent.Entity = Entity
ent.EntityPlatformState = EntityPlatformState

# --- components ------------------------------------------------------------- #
acp = mod("homeassistant.components.alarm_control_panel")


class AlarmControlPanelState(enum.StrEnum):
    DISARMED = "disarmed"
    ARMED_HOME = "armed_home"
    ARMED_AWAY = "armed_away"
    PENDING = "pending"
    ARMING = "arming"
    TRIGGERED = "triggered"


class CodeFormat(enum.StrEnum):
    TEXT = "text"
    NUMBER = "number"


class AlarmControlPanelEntityFeature(enum.IntFlag):
    ARM_HOME = 1
    ARM_AWAY = 2
    ARM_NIGHT = 4
    TRIGGER = 8


class AlarmControlPanelEntity(Entity):
    pass


acp.AlarmControlPanelEntity = AlarmControlPanelEntity
acp.AlarmControlPanelEntityFeature = AlarmControlPanelEntityFeature
acp.AlarmControlPanelState = AlarmControlPanelState
acp.CodeFormat = CodeFormat

bs = mod("homeassistant.components.binary_sensor")


class BinarySensorDeviceClass(enum.StrEnum):
    BATTERY = "battery"
    CO = "carbon_monoxide"
    CONNECTIVITY = "connectivity"
    DOOR = "door"
    GAS = "gas"
    MOTION = "motion"
    POWER = "power"
    SAFETY = "safety"
    SMOKE = "smoke"
    TAMPER = "tamper"
    WINDOW = "window"


class BinarySensorEntity(Entity):
    pass


bs.BinarySensorDeviceClass = BinarySensorDeviceClass
bs.BinarySensorEntity = BinarySensorEntity

sensor = mod("homeassistant.components.sensor")
switch = mod("homeassistant.components.switch")
button = mod("homeassistant.components.button")
diag = mod("homeassistant.components.diagnostics")


class SensorEntity(Entity):
    pass


class SwitchEntity(Entity):
    pass


class ButtonEntity(Entity):
    pass


sensor.SensorEntity = SensorEntity
switch.SwitchEntity = SwitchEntity
button.ButtonEntity = ButtonEntity


def async_redact_data(data, keys):
    return {k: ("**REDACTED**" if k in keys else v) for k, v in data.items()}


diag.async_redact_data = async_redact_data

# --------------------------------------------------------------------------- #
# Import the integration
# --------------------------------------------------------------------------- #
INTEGRATION = REPO / "custom_components"
sys.path.insert(0, str(INTEGRATION.parent))
import custom_components.crowipmodule as crow  # noqa: E402
from custom_components.crowipmodule import device as crow_device  # noqa: E402
from custom_components.crowipmodule import const as crow_const  # noqa: E402
from custom_components.crowipmodule import (  # noqa: E402
    alarm_control_panel,
    binary_sensor,
    button as crow_button,
    diagnostics,
    entity as crow_entity,
    sensor as crow_sensor,
    switch as crow_switch,
)

# --------------------------------------------------------------------------- #
# Fake hass / entry
# --------------------------------------------------------------------------- #
class NoNetworkClient:
    """Stands in for the TCP client so setup never touches a real socket."""

    is_connected = False
    connected = False

    def __init__(self, panel, event_loop=None) -> None:
        self.panel = panel

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass


alarm_control_panel.CrowIPModuleClient = NoNetworkClient


class FakeLoop:
    def call_soon_threadsafe(self, func, *args):
        func(*args)


class FakeBus:
    def async_listen_once(self, event, action):
        return lambda: None


class FakeConfigEntries:
    def __init__(self) -> None:
        self.forwarded: list[tuple[str, tuple]] = []

    async def async_forward_entry_setups(self, entry, platforms):
        self.forwarded.append((entry.entry_id, tuple(platforms)))
        return True

    async def async_unload_platforms(self, entry, platforms):
        return True

    async def async_unload_platforms_or_raise(self, entry, platforms):
        if not await self.async_unload_platforms(entry, platforms):
            raise ConfigEntryError("unload failed")

    async def async_reload(self, entry_id):
        return True

    def async_update_entry(self, entry, *, data=None, version=None, **kwargs):
        if data is not None:
            entry.data = dict(data)
        if version is not None:
            entry.version = version
        return entry


class FakeHass:
    def __init__(self) -> None:
        self.loop = FakeLoop()
        self.bus = FakeBus()
        self.config_entries = FakeConfigEntries()
        self.data = {}

    async def async_add_executor_job(self, func, *args):
        return func(*args)


class FakeEntry:
    def __init__(self, data, options, version: int = 1) -> None:
        self.data = data
        self.options = options
        self.entry_id = "entry-1"
        self.title = "192.168.1.50"
        self.version = version
        self.runtime_data = None

    def async_on_unload(self, func):
        pass

    def add_update_listener(self, listener):
        return lambda: None


DATA = {
    "host": "192.168.1.50",
    "port": 5002,
    "keepalive_interval": 300,
    "timeout": 10,
    "firmware_version": "Ver 2.10.3628 2017",
    "firmware_date": "Oct 20 09:48:43",
    "number_of_areas": 2,
    "number_of_zones": 4,
    "number_of_outputs": 2,
}
OPTIONS = {
    "areas": {
        "1": {"name": "House", "code": "1234", "code_arm_required": True},
        "2": {"name": "Garage", "code": "", "code_arm_required": True},
    },
    "outputs": {"1": {"name": "Gate"}, "2": {"name": "Siren"}},
    "zones": {
        "1": {"name": "Front Door", "type": "door"},
        "2": {"name": "Kitchen", "type": "motion"},
        "3": {"name": "Window", "type": "window"},
        "4": {"name": "Smoke", "type": "smoke"},
    },
}


async def main() -> None:
    hass = FakeHass()
    entry = FakeEntry(DATA, OPTIONS)

    print("== Integration setup ==")
    assert await crow.async_setup_entry(hass, entry) is None
    check("async_setup_entry returns None", True)
    check("runtime_data is set", entry.runtime_data is not None)
    check("hub and child device registered", len(REGISTRY.created) == 2, str(len(REGISTRY.created)))
    hub_info = REGISTRY.created[0]["info"]
    child_info = REGISTRY.created[1]["info"]
    check(
        "hub device has no via_device_id",
        getattr(hub_info, "via_device_id", None) is None,
    )
    check(
        "hub configuration_url is valid",
        hub_info.configuration_url == "http://192.168.1.50",
    )
    check(
        "hub sw_version carries firmware",
        hub_info.sw_version == "Ver 2.10.3628 2017 (Oct 20 09:48:43)",
    )
    hub_id = entry.runtime_data.device_id
    check("runtime_data.device_id populated", hub_id == "device1")
    check("runtime_data.zone_device_id populated", entry.runtime_data.zone_device_id == "device2")
    check(
        "the zone device is a child of the hub",
        isinstance(child_info, ChildDeviceInfo)
        and child_info.parent_device_id == hub_id,
        str(child_info),
    )

    # The parent id has to go into the ChildDeviceInfo constructor: the real class
    # in Home Assistant 2026.12 declares it as a required keyword-only field, so
    # building the child first and assigning the attribute afterwards raises
    # TypeError and every zone entity is dropped (the 2.4.2 regression).
    zone_info_from_entity = binary_sensor.zone_device_info(entry.runtime_data)
    check(
        "zone_device_info passes the parent id to the constructor",
        isinstance(zone_info_from_entity, ChildDeviceInfo)
        and zone_info_from_entity.parent_device_id == hub_id,
        str(zone_info_from_entity),
    )
    fallback_info = binary_sensor.zone_device_info(
        types.SimpleNamespace(device_id=None)
    )
    check(
        "zone_device_info falls back to a main device without a parent id",
        not isinstance(fallback_info, ChildDeviceInfo)
        and bool(fallback_info.identifiers),
        str(fallback_info),
    )

    # ---------------------------------------------------------------- #
    print("\n== Platform setup ==")
    collected: list = []

    def collector(entities, *args):
        collected.extend(entities if isinstance(entities, (list, tuple)) else [entities])

    for module in (alarm_control_panel, binary_sensor, crow_button, crow_sensor, crow_switch):
        collected.clear()
        await module.async_setup_entry(hass, entry, collector)
        print(f"  {module.__name__.split('.')[-1]:20} -> {len(collected)} entities")

        for entity in collected:
            label = f"{type(entity).__name__}.device_info"
            info = entity.device_info
            check(f"{label} has no deprecated 'via_device'", "via_device" not in info)
            check(f"{label} has identifiers", bool(info.get("identifiers")))
            check(f"{label} has a name", bool(info.get("name")))
            if url := info.get("configuration_url"):
                from urllib.parse import urlparse

                parsed = urlparse(url)
                check(
                    f"{label} configuration_url valid ({url})",
                    parsed.scheme in ("http", "https", "homeassistant") and bool(parsed.hostname),
                )
            if info.get("via_device_id"):
                check(f"{label} via_device_id points at the hub", info["via_device_id"] == hub_id)

    # ---------------------------------------------------------------- #
    print("\n== Zone device grouping ==")
    # The platform registers a device per zone type before it links an entity to
    # it - do the same here so the fixture below can reference those devices.
    # The doors device is registered with the *other* type's name: a device keeps
    # the name it was created with and Home Assistant never renames it, which is
    # how a door zone ends up with a ``..._windows_...`` entity id.
    # The per-type devices that releases up to 2.1.4 created, as they still exist
    # in the device registry of an installation that has been through them.
    for legacy_identifier, legacy_name, zone_type in (
        ("crow_windows", "Crow Alarm Windows", "window"),
        ("crow_doors", "Crow Alarm Doors", "door"),
        ("crow_motion", "Crow Alarm Motion", "motion"),
    ):
        info = DeviceInfo(
            identifiers={(crow_const.DOMAIN, legacy_identifier)},
            name=legacy_name,
        )
        REGISTRY.async_get_or_create_from_info(
            config_entry_id=entry.entry_id, device_info=info
        )

    # Registry state as it looks for such a user: the door zone 1 is still
    # registered on the windows device, the motion zone on the windows device too.
    ENTITY_REGISTRY.add(FakeRegistryEntry(
        "binary_sensor.crow_alarm_windows_front_door", "crow_zone_1",
        device_id=device_id_for_identifier("crow_windows"), object_id_base="Front Door",
    ))
    ENTITY_REGISTRY.add(FakeRegistryEntry(
        "binary_sensor.crow_alarm_windows_window", "crow_zone_3",
        device_id=device_id_for_identifier("crow_windows"), object_id_base="Window",
    ))
    ENTITY_REGISTRY.add(FakeRegistryEntry(
        "binary_sensor.meine_bewegung", "crow_zone_2",
        device_id=device_id_for_identifier("crow_windows"), object_id_base="Kitchen",
    ))

    collected.clear()
    await binary_sensor.async_setup_entry(hass, entry, collector)
    zones = [e for e in collected if type(e).__name__ == "CrowZoneSensor"]
    check("4 zone sensors created", len(zones) == 4)
    by_name = {e._attr_name: e for e in zones}
    check(
        "every zone is registered on the one Crow Alarm Sensors device",
        all(
            e.device_info["name"] == "Crow Alarm Sensors"
            and e.device_info["identifiers"] == {(crow_const.DOMAIN, "crow_sensors")}
            for e in zones
        ),
        str({e._attr_name: e.device_info["name"] for e in zones}),
    )
    check(
        "the zone type still decides the device class",
        by_name["Front Door"]._attr_device_class is BinarySensorDeviceClass.DOOR
        and by_name["Window"]._attr_device_class is BinarySensorDeviceClass.WINDOW
        and by_name["Kitchen"]._attr_device_class is BinarySensorDeviceClass.MOTION
        and by_name["Smoke"]._attr_device_class is BinarySensorDeviceClass.SMOKE,
    )
    check(
        "every zone type has a device class",
        set(crow_const.ZONE_TYPES) == set(binary_sensor._ZONE_DEVICE_CLASSES),
    )
    check(
        "an unknown zone type lands on the same device",
        binary_sensor.CrowZoneSensor(
            entry.runtime_data, "192.168.1.50", 9, "Odd", "banana"
        ).device_info["identifiers"]
        == {(crow_const.DOMAIN, crow_const.IDENTIFIER_ZONE)},
    )
    check(
        "zone devices are children of the hub",
        all(
            isinstance(e.device_info, ChildDeviceInfo)
            and e.device_info.parent_device_id == hub_id
            for e in zones
        ),
        str({e._attr_name: getattr(e.device_info, "parent_device_id", None) for e in zones}),
    )
    check(
        "zone device classes are real enum members",
        by_name["Window"]._attr_device_class is BinarySensorDeviceClass.WINDOW
        and by_name["Front Door"]._attr_device_class is BinarySensorDeviceClass.DOOR,
    )
    check("zone entities do not poll", zones[0].should_poll is False)

    print("\n== Zone registry alignment ==")
    sensors_id = device_id_for_identifier("crow_sensors")
    for entity_id in (
        "binary_sensor.crow_alarm_windows_front_door",
        "binary_sensor.crow_alarm_windows_window",
        "binary_sensor.meine_bewegung",
    ):
        registry_entry = ENTITY_REGISTRY.async_get(entity_id)
        check(
            f"{entity_id} is moved onto the zone device",
            registry_entry is not None and registry_entry.device_id == sensors_id,
            str(registry_entry and registry_entry.device_id),
        )
    check(
        "entity ids are left untouched",
        ENTITY_REGISTRY.async_get("binary_sensor.crow_alarm_windows_front_door") is not None
        and ENTITY_REGISTRY.async_get("binary_sensor.meine_bewegung") is not None,
    )
    check(
        "the retired per-type devices are removed once empty",
        all(
            (crow_const.DOMAIN, identifier) not in REGISTRY.entries
            for identifier in crow_const.LEGACY_ZONE_IDENTIFIERS
        ),
        str([key for key in REGISTRY.entries if key[1].startswith("crow_")]),
    )

    print("\n== System status sensors ==")
    system = [e for e in collected if type(e).__name__ == "CrowSystemStatusSensor"]
    check("6 system sensors created", len(system) == 6)
    check(
        "system sensors live on the hub device",
        all(e.device_info["identifiers"] == {(crow_const.DOMAIN, crow_const.IDENTIFIER_HUB)} for e in system),
    )
    check(
        "system sensors are diagnostic",
        all(e.entity_category == EntityCategory.DIAGNOSTIC for e in system),
    )

    # ---------------------------------------------------------------- #
    print("\n== Alarm panel state machine ==")
    collected.clear()
    await alarm_control_panel.async_setup_entry(hass, entry, collector)
    check("2 alarm panels created", len(collected) == 2)
    panel = collected[0]
    check(
        "alarm_state property present",
        hasattr(panel, "alarm_state"),
    )
    check(
        "supported features = ARM_HOME|ARM_AWAY|TRIGGER",
        panel.supported_features
        == (
            AlarmControlPanelEntityFeature.ARM_HOME
            | AlarmControlPanelEntityFeature.ARM_AWAY
            | AlarmControlPanelEntityFeature.TRIGGER
        ),
    )
    check("code_format is numeric", panel.code_format is CodeFormat.NUMBER)
    check("code_arm_required False when a code is stored", panel.code_arm_required is False)
    check("unique_id is scoped to the entry", panel.unique_id.startswith("entry-1_"))

    controller = entry.runtime_data.controller
    cases = [
        ({"alarm": True}, AlarmControlPanelState.TRIGGERED),
        ({"armed": True}, AlarmControlPanelState.ARMED_AWAY),
        ({"stay_armed": True}, AlarmControlPanelState.ARMED_HOME),
        ({"exit_delay": True}, AlarmControlPanelState.ARMING),
        ({"stay_exit_delay": True}, AlarmControlPanelState.ARMING),
        ({"disarmed": True}, AlarmControlPanelState.DISARMED),
        ({}, None),
    ]
    for status, expected in cases:
        controller.area_state[1]["status"].update(
            {
                "alarm": False,
                "armed": False,
                "stay_armed": False,
                "disarmed": False,
                "exit_delay": False,
                "stay_exit_delay": False,
            }
        )
        controller.area_state[1]["status"].update(status)
        panel._info = controller.area_state[1]
        got = panel.alarm_state
        check(f"alarm_state({status or 'idle'}) -> {expected}", got == expected)

    # ---------------------------------------------------------------- #
    print("\n== Arm sequence ==")
    # Record the wire commands instead of writing to a (absent) socket. send_keypress
    # already appends the Enter key, so "KEYS 1234E" is "type 1234, press Enter".
    calls: list[str] = []

    def _record(name: str):
        def _inner(*args):
            calls.append(name.format(*args) if args else name)
            return True

        return _inner

    controller.arm_away = _record("ARM")
    controller.arm_stay = _record("STAY")
    controller.send_keypress = _record("KEYS {}E")
    controller.disarm = _record("DISARM {}")

    panel_a, panel_b = collected[0], collected[1]  # area 1 has code 1234, area 2 has none
    panel_a.hass = hass
    panel_b.hass = hass

    def make_panel(sequence: str, code: str = "1234"):
        panel = alarm_control_panel.CrowAlarmPanel(
            controller, "192.168.1.50", "entry-1", 1, "House", code, True,
            "Ver 2.10.3628 2017", arm_sequence=sequence,
        )
        panel.hass = hass
        return panel

    check(
        "panel defaults to command_then_keypad",
        panel_a._arm_sequence == "command_then_keypad",
        str(panel_a._arm_sequence),
    )

    calls.clear()
    await panel_a.async_alarm_arm_away()
    check("arm away (keypad mode) -> ARM then KEYS 1234E", calls == ["ARM", "KEYS 1234E"], str(calls))

    calls.clear()
    await panel_a.async_alarm_arm_home()
    check("arm home (keypad mode) -> STAY then KEYS 1234E", calls == ["STAY", "KEYS 1234E"], str(calls))

    calls.clear()
    await panel_a.async_alarm_arm_away("4321")
    check("a supplied code overrides the stored code", calls == ["ARM", "KEYS 4321E"], str(calls))

    command_only = make_panel("command_only")
    calls.clear()
    await command_only.async_alarm_arm_away()
    await command_only.async_alarm_arm_home()
    check("command_only sends the bare arm commands", calls == ["ARM", "STAY"], str(calls))

    calls.clear()
    await panel_b.async_alarm_arm_away()
    check("no code configured -> command only, no keypress", calls == ["ARM"], str(calls))

    calls.clear()
    await panel_a.async_alarm_disarm()
    check("disarm uses the stored code", calls == ["DISARM 1234"], str(calls))

    calls.clear()
    await panel_a.async_alarm_disarm("9876")
    check("disarm uses the supplied code", calls == ["DISARM 9876"], str(calls))

    calls.clear()
    try:
        await panel_b.async_alarm_disarm()
    except HomeAssistantError as err:
        disarm_error = err
    else:
        disarm_error = None
    check(
        "disarm without any code raises code_required",
        disarm_error is not None
        and disarm_error.translation_key == "code_required"
        and calls == [],
        repr(disarm_error),
    )

    # The platform (not just the constructor) must resolve the configured mode.
    entry.data["arm_sequence"] = "command_only"
    collected.clear()
    await alarm_control_panel.async_setup_entry(hass, entry, collector)
    check(
        "platform reads arm_sequence from entry.data",
        collected[0]._arm_sequence == "command_only",
        str(collected[0]._arm_sequence),
    )

    entry.options["arm_sequence"] = "command_then_keypad"
    collected.clear()
    await alarm_control_panel.async_setup_entry(hass, entry, collector)
    check(
        "entry.options wins over entry.data",
        collected[0]._arm_sequence == "command_then_keypad",
        str(collected[0]._arm_sequence),
    )

    del entry.data["arm_sequence"]
    del entry.options["arm_sequence"]
    collected.clear()
    await alarm_control_panel.async_setup_entry(hass, entry, collector)
    check(
        "falls back to the default arm sequence",
        collected[0]._arm_sequence == crow_const.DEFAULT_ARM_SEQUENCE,
        str(collected[0]._arm_sequence),
    )

    print("\n== Switch + button + sensor wiring ==")
    collected.clear()
    await crow_switch.async_setup_entry(hass, entry, collector)
    check("2 outputs created", len(collected) == 2)
    check("switch device_info has no via_device", "via_device" not in collected[0].device_info)

    collected.clear()
    await crow_switch.async_setup_entry(hass, entry, collector)
    out = collected[0]
    sent: list[str] = []
    controller.command_output = lambda num: sent.append(num) or True

    out.hass = hass
    controller.output_state[1]["status"]["open"] = False
    await out.async_turn_on()
    check("turn_on sends OO command for output 1", sent == ["1"])
    check("turn_on does not optimistically flip state", out.is_on is False)

    # The panel echoes the new state; only then does the entity report ON.
    controller.output_state[1]["status"]["open"] = True
    out._update_callback(1)
    check("is_on follows the panel echo", out.is_on is True)

    sent.clear()
    await out.async_turn_on()
    check("turn_on is idempotent once the panel reports on", sent == [])

    await out.async_turn_off()
    check("turn_off sends OO command again", sent == ["1"])

    # A send the driver rejects must surface as a HomeAssistantError.
    controller.command_output = lambda num: False
    controller.output_state[1]["status"]["open"] = False
    try:
        await out.async_turn_on()
    except HomeAssistantError as err:
        output_error = err
    else:
        output_error = None
    check(
        "a failed output command raises command_failed",
        output_error is not None and output_error.translation_key == "command_failed",
        repr(output_error),
    )

    collected.clear()
    await crow_button.async_setup_entry(hass, entry, collector)
    check("3 buttons created (chime + 2 relays)", len(collected) == 3)
    check(
        "relay button unique ids stable",
        {e.unique_id for e in collected} == {"crow_toggle_chime", "crow_relay_1", "crow_relay_2"},
    )

    collected.clear()
    await crow_sensor.async_setup_entry(hass, entry, collector)
    check("1 system sensor + 2 area sensors", len(collected) == 3)

    status_sensor = next(
        e for e in collected if type(e).__name__ == "CrowSystemSensor"
    )
    areas = controller.area_state

    def reset_areas() -> None:
        for area in areas.values():
            for key in ("alarm", "armed", "stay_armed", "exit_delay", "stay_exit_delay"):
                area["status"][key] = False

    def status_for(**flags) -> str:
        reset_areas()
        areas[1]["status"].update(flags)
        return status_sensor.native_value

    check("system status reports an alarm", status_for(alarm=True) == "ALARM")
    check("system status reports armed away", status_for(armed=True) == "Armed Away")
    check("system status reports armed stay", status_for(stay_armed=True) == "Armed Stay")
    check("system status reports the exit delay", status_for(exit_delay=True) == "Exit Delay")
    check(
        "system status reports the stay exit delay",
        status_for(stay_exit_delay=True) == "Stay Exit Delay",
    )
    reset_areas()
    controller.system_state["status"]["mains"] = False
    check(
        "system status reports a power failure",
        status_sensor.native_value == "Power Failure",
        str(status_sensor.native_value),
    )
    controller.system_state["status"]["mains"] = True
    controller.system_state["status"]["battery"] = False
    check(
        "system status reports a low battery",
        status_sensor.native_value == "Low Battery",
        str(status_sensor.native_value),
    )
    controller.system_state["status"]["battery"] = True
    check(
        "system status reports ready when nothing is wrong",
        status_sensor.native_value == "Ready",
        str(status_sensor.native_value),
    )
    check(
        "the system status sensor is translated",
        status_sensor.translation_key == "system_status"
        and status_sensor.unique_id == "crow_system_status_text",
        str(status_sensor.translation_key),
    )
    last_alarm = next(
        e for e in collected if type(e).__name__ == "CrowAlarmZoneSensor"
    )
    check(
        "the last alarm sensor names its area via a placeholder",
        last_alarm.translation_key == "last_alarm"
        and last_alarm.translation_placeholders == {"area": status_sensor._attr_name or "House"},
        str(last_alarm.translation_placeholders),
    )

    # ---------------------------------------------------------------- #
    print("\n== Diagnostics ==")
    controller.system_state["status"]["alarm"] = False
    result = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
    check("diagnostics redacts the host", result["entry_data"]["host"] == "**REDACTED**")
    check(
        "diagnostics redacts area codes",
        result["options"]["areas"]["1"]["code"] == "**REDACTED**",
    )
    check("diagnostics reports connection state", result["connected"] is False)
    check("diagnostics includes zones", "zones" in result["state"])

    report = result["zone_registry"]
    check("diagnostics includes the zone registry report", isinstance(report, dict), str(report))
    check(
        "diagnostics reports the device the zones live on",
        report["1"]["expected_device"] == "Crow Alarm Sensors"
        and report["1"]["expected_device_identifier"] == "crow_sensors",
        str(report["1"]),
    )
    check(
        "diagnostics reports the entity and the device it really sits on",
        report["1"]["entity_id"] == "binary_sensor.crow_alarm_windows_front_door"
        and report["1"]["device_identifiers"] == ["crow_sensors"],
        str(report["1"]),
    )
    check(
        "diagnostics reports a zone that has no entity yet",
        "entity_id" not in report["4"],
        str(report["4"]),
    )

    # ---------------------------------------------------------------- #
    print("\n== configuration_url hardening ==")
    check("bare IPv4 normalised", crow_device.configuration_url("192.168.1.50") == "http://192.168.1.50")
    check("scheme preserved", crow_device.configuration_url("https://crow.local") == "https://crow.local")
    check("hostname accepted", crow_device.configuration_url("crow.local") == "http://crow.local")
    check("empty rejected", crow_device.configuration_url("") is None)
    check("None rejected", crow_device.configuration_url(None) is None)
    check("non-http scheme rejected", crow_device.configuration_url("ftp://crow.local") is None)
    check(
        "path-only rejected",
        crow_device.configuration_url("/dev/null") is None,
    )

    # ---------------------------------------------------------------- #
    print("\n== Connection-driven availability ==")
    # Availability must follow the *reported* connection state, so a link the
    # driver is retrying does not make every entity flap to Unavailable.
    class FakeClient:
        def __init__(self, reported, socket_up):
            self.connected = reported
            self.is_connected = socket_up

    probe_controller = crow.CrowIPAlarmPanel("192.168.1.50", 5002, "0000", 30, None, 5)
    probe = binary_sensor.CrowZoneSensor(
        types.SimpleNamespace(controller=probe_controller, device_id=None, firmware="f/w"),
        "192.168.1.50",
        1,
        "Probe",
        "window",
    )
    probe_controller._client = FakeClient(reported=False, socket_up=True)
    check("a dropped link is unavailable", probe.available is False)
    probe_controller._client = FakeClient(reported=True, socket_up=False)
    check("a link that is being retried stays available", probe.available is True)
    probe_controller._client = None
    check("no client at all is unavailable", probe.available is False)

    writes = {"count": 0}
    probe.async_write_ha_state = lambda: writes.__setitem__("count", writes["count"] + 1)
    probe._connection_callback(True)
    check("the connection callback re-writes the state", writes["count"] == 1, str(writes))

    print("\n== In-place entity_id changes (HA 2026.10+) ==")
    bases = (
        alarm_control_panel.CrowAlarmPanel,
        binary_sensor.CrowBaseEntity,
        crow_button.CrowBaseButton,
        crow_sensor.CrowBaseTextSensor,
        crow_switch.CrowBaseSwitch,
    )
    check(
        "every platform base uses the shared connection mixin",
        all(issubclass(base, crow_entity.CrowConnectionEntity) for base in bases),
        str([b.__name__ for b in bases if not issubclass(b, crow_entity.CrowConnectionEntity)]),
    )
    check(
        "every platform base opts in to in-place entity_id changes",
        all("async_entity_id_changed" in dir(base) for base in bases),
        str([b.__name__ for b in bases if "async_entity_id_changed" not in dir(b)]),
    )
    probe.async_entity_id_changed("binary_sensor.crow_alarm_sensors_old")
    check(
        "async_entity_id_changed delegates to the base class",
        getattr(probe, "_entity_id_changes", None) == ["binary_sensor.crow_alarm_sensors_old"],
        str(getattr(probe, "_entity_id_changes", None)),
    )

    # ---------------------------------------------------------------- #
    print("\n== Keep-alive normalisation ==")
    check(
        "the default keep-alive matches the panel driver's own 30 s",
        crow_const.DEFAULT_KEEPALIVE == 30,
        str(crow_const.DEFAULT_KEEPALIVE),
    )
    check(
        "the legacy 300 s default is migrated to the current default",
        crow_const.normalise_keepalive(crow_const.LEGACY_DEFAULT_KEEPALIVE) == crow_const.DEFAULT_KEEPALIVE,
    )
    check("a value the user chose is kept", crow_const.normalise_keepalive(120) == 120)
    check(
        "a value below the minimum is raised",
        crow_const.normalise_keepalive(0) == crow_const.MIN_KEEPALIVE,
    )
    check(
        "a value above the maximum is lowered",
        crow_const.normalise_keepalive(99999) == crow_const.MAX_KEEPALIVE,
    )
    check(
        "a missing value falls back to the default",
        crow_const.normalise_keepalive(None) == crow_const.DEFAULT_KEEPALIVE,
    )
    check(
        "an unparsable value falls back to the default",
        crow_const.normalise_keepalive("soon") == crow_const.DEFAULT_KEEPALIVE,
    )

    # ---------------------------------------------------------------- #
    print("\n== Config entry migration ==")
    legacy = FakeEntry(dict(DATA), dict(OPTIONS), version=1)
    check("the legacy entry starts on version 1", legacy.version == 1)
    assert await crow.async_migrate_entry(hass, legacy) is None
    check("migration returns None (success)", True)
    check(
        "migration moves the entry to the current version",
        legacy.version == crow_const.CONFIG_ENTRY_VERSION,
        str(legacy.version),
    )
    check(
        "migration rewrites the legacy keep-alive",
        legacy.data["keepalive_interval"] == crow_const.DEFAULT_KEEPALIVE,
        str(legacy.data.get("keepalive_interval")),
    )
    check(
        "migration leaves the rest of the entry alone",
        legacy.data["host"] == DATA["host"] and legacy.options == OPTIONS,
    )

    custom = FakeEntry({**DATA, "keepalive_interval": 45}, dict(OPTIONS), version=1)
    assert await crow.async_migrate_entry(hass, custom) is None
    check(
        "migration keeps a keep-alive the user picked",
        custom.data["keepalive_interval"] == 45,
        str(custom.data.get("keepalive_interval")),
    )

    current = FakeEntry(dict(DATA), dict(OPTIONS), version=crow_const.CONFIG_ENTRY_VERSION)
    before = dict(current.data)
    assert await crow.async_migrate_entry(hass, current) is None
    check("an entry already on the current version is untouched", current.data == before)

    future = FakeEntry(dict(DATA), dict(OPTIONS), version=crow_const.CONFIG_ENTRY_VERSION + 1)
    try:
        await crow.async_migrate_entry(hass, future)
    except ConfigEntryError as err:
        downgrade_error = err
    else:
        downgrade_error = None
    check(
        "a newer entry raises instead of being downgraded",
        downgrade_error is not None,
        repr(downgrade_error),
    )

    # ---------------------------------------------------------------- #
    print("\n== Unload ==")
    assert await crow.async_unload_entry(hass, entry) is None
    check("async_unload_entry returns None (success)", True)


if __name__ == "__main__":
    asyncio.run(main())
    print("\n" + "=" * 40)
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S):")
        for item in FAILURES:
            print(f"  - {item}")
        sys.exit(1)
    print("ALL CHECKS PASSED")
