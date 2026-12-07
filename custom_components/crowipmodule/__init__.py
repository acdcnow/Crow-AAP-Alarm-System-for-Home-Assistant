"""Crow/AAP IP Module init file."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PORT,
    CONF_TIMEOUT,
    EVENT_HOMEASSISTANT_STOP,
    Platform,
)
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    CONF_FW_DATE,
    CONF_FW_VERSION,
    CONF_KEEP_ALIVE,
    CONF_ZONES,
    CONFIG_ENTRY_VERSION,
    DEFAULT_FW_DATE,
    DEFAULT_FW_VERSION,
    DEFAULT_KEEPALIVE,
    DEFAULT_TIMEOUT,
    DEVICE_NAME,
    DEVICE_NAME_ZONE,
    DOMAIN,
    IDENTIFIER_HUB,
    MODEL_IP_MODULE,
    SIGNAL_AREA_UPDATE,
    SIGNAL_CONNECTION_UPDATE,
    SIGNAL_OUTPUT_UPDATE,
    SIGNAL_SYSTEM_UPDATE,
    SIGNAL_ZONE_UPDATE,
    normalise_keepalive,
)
from .device import CrowRuntimeData, build_device_info, build_zone_device_info
from .pycrowipmodule import CrowIPAlarmPanel

_LOGGER = logging.getLogger(__name__)

#: Consecutive failed connect attempts before Home Assistant shows a repair.
CONNECT_FAILURE_REPAIR_THRESHOLD = 5

#: Repair issue id; stable so it can be deleted again on the next connect.
CONNECTION_LOST_ISSUE_ID = "connection_lost"

PLATFORMS = [
    Platform.ALARM_CONTROL_PANEL,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Migrate a config entry to :data:`CONFIG_ENTRY_VERSION`.

    Version 2 normalises ``keepalive_interval``. Entries created before 2.2.0
    still carry the old 300 s default, which is long enough for the IP module to
    close the idle socket by itself - the cause of the "unavailable, then
    connected again" flapping and of most of the state churn. A value the user
    picked themselves is only clamped into the supported range.
    """
    if entry.version > CONFIG_ENTRY_VERSION:
        raise ConfigEntryError(
            f"Cannot downgrade the Crow IP Module entry {entry.entry_id} from "
            f"version {entry.version} to {CONFIG_ENTRY_VERSION}"
        )

    if entry.version < CONFIG_ENTRY_VERSION:
        previous = entry.data.get(CONF_KEEP_ALIVE)
        new_data = dict(entry.data)
        new_data[CONF_KEEP_ALIVE] = normalise_keepalive(
            previous if previous is not None else DEFAULT_KEEPALIVE
        )
        hass.config_entries.async_update_entry(
            entry, data=new_data, version=CONFIG_ENTRY_VERSION
        )
        if new_data[CONF_KEEP_ALIVE] != previous:
            _LOGGER.info(
                "Crow IP Module keep-alive changed from %s to %s seconds so the "
                "module does not close the idle connection by itself",
                previous,
                new_data[CONF_KEEP_ALIVE],
            )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Set up Crow IP Module from a config entry."""
    _LOGGER.info("Starting Crow IP Module setup for entry: %s", entry.title)
    
    host = entry.data[CONF_HOST]
    port = entry.data[CONF_PORT]
    # Normalise here as well as in the migration: an entry that has just been
    # migrated reloads immediately, so setup runs against the already corrected
    # value, and a value that slipped in some other way cannot flood the panel.
    keep_alive = normalise_keepalive(
        entry.data.get(CONF_KEEP_ALIVE, DEFAULT_KEEPALIVE)
    )
    connection_timeout = entry.data.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)

    try:
        controller = CrowIPAlarmPanel(
            host, port, "0000", keep_alive, None, connection_timeout
        )
    except Exception as err:  # noqa: BLE001 - surface any constructor problem
        raise ConfigEntryError(
            f"Failed to initialise the CrowIPAlarmPanel object: {err}"
        ) from err

    zone_options = entry.options.get(CONF_ZONES) or {}
    controller.zone_areas = {
        int(zone): int(info.get("area", 1))
        for zone, info in zone_options.items()
        if str(zone).isdigit()
    }

    fw_version = entry.data.get(CONF_FW_VERSION, DEFAULT_FW_VERSION)
    fw_date = entry.data.get(CONF_FW_DATE, DEFAULT_FW_DATE)
    entry.runtime_data = CrowRuntimeData(
        controller=controller,
        entry_id=entry.entry_id,
        firmware=f"{fw_version} ({fw_date})",
    )

    # The panel client runs in its own thread, so every callback has to hop back
    # onto the event loop before it may touch Home Assistant state.
    def _thread_safe_send(signal, data):
        hass.loop.call_soon_threadsafe(async_dispatcher_send, hass, signal, data)

    def zones_updated_callback(data):
        _thread_safe_send(SIGNAL_ZONE_UPDATE, data)

    def areas_updated_callback(data):
        _thread_safe_send(SIGNAL_AREA_UPDATE, data)

    def system_updated_callback(data):
        _thread_safe_send(SIGNAL_SYSTEM_UPDATE, data)

    def output_updated_callback(data):
        _thread_safe_send(SIGNAL_OUTPUT_UPDATE, data)

    def _async_delete_connection_issue():
        ir.async_delete_issue(hass, DOMAIN, CONNECTION_LOST_ISSUE_ID)

    def _async_create_connection_issue():
        ir.async_create_issue(
            hass,
            DOMAIN,
            CONNECTION_LOST_ISSUE_ID,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=CONNECTION_LOST_ISSUE_ID,
            translation_placeholders={"host": host, "port": str(port)},
        )

    def connected_callback(data):
        """Called by the client on connect (True) and disconnect (False).

        The client only calls this on a real transition, so a blip that heals
        within one reconnect is never reported. There is deliberately no "refresh
        everything" broadcast here: the driver asks for a full status on connect
        and only forwards the values that actually changed, so re-broadcasting
        would rewrite every entity a second time for nothing.
        """
        connected = bool(data)
        if not connected:
            _LOGGER.warning("Connection lost to Crow IP Module.")
            _thread_safe_send(SIGNAL_CONNECTION_UPDATE, False)
            return

        _LOGGER.info("Successfully connected to Crow IP Module at %s", host)
        hass.loop.call_soon_threadsafe(_async_delete_connection_issue)
        _thread_safe_send(SIGNAL_CONNECTION_UPDATE, True)

    def connection_fail_callback(_data):
        """A connect attempt failed; the driver keeps retrying on its own."""
        _LOGGER.debug("Connect attempt to %s failed; retrying with backoff.", host)

    def connect_failed_callback(consecutive_failures):
        """Show one repair issue after a sustained outage."""
        if consecutive_failures < CONNECT_FAILURE_REPAIR_THRESHOLD:
            return
        hass.loop.call_soon_threadsafe(_async_create_connection_issue)

    controller.callback_zone_state_change = zones_updated_callback
    controller.callback_area_state_change = areas_updated_callback
    controller.callback_system_state_change = system_updated_callback
    controller.callback_output_state_change = output_updated_callback
    controller.callback_connected = connected_callback
    controller.callback_login_timeout = connection_fail_callback
    controller.callback_connect_failed = connect_failed_callback

    # Register the main panel before the platforms are set up. The zone device is
    # a child of it, and a child needs its parent to exist first.
    device_registry = dr.async_get(hass)
    hub_device = device_registry.async_get_or_create_from_info(
        config_entry_id=entry.entry_id,
        device_info=build_device_info(
            name=DEVICE_NAME,
            host=host,
            identifier=IDENTIFIER_HUB,
            model=MODEL_IP_MODULE,
            sw_version=entry.runtime_data.firmware,
        ),
    )
    entry.runtime_data.device_id = hub_device.id

    # Create (or convert) the zone device as a child of the panel in one place,
    # before any platform runs. Registering it as a main device in the same setup
    # would conflict with the conversion.
    try:
        zone_device = device_registry.async_get_or_create_child_from_info(
            config_entry_id=entry.entry_id,
            device_info=build_zone_device_info(
                name=DEVICE_NAME_ZONE,
                parent_device_id=hub_device.id,
            ),
        )
        entry.runtime_data.zone_device_id = zone_device.id
    except Exception as err:  # noqa: BLE001 - entities can still register it
        _LOGGER.warning(
            "Could not register the Crow Alarm Sensors child device: %s", err
        )

    _LOGGER.info("Starting CrowIpModule background thread...")
    await hass.async_add_executor_job(controller.start)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _async_stop(_event: Event) -> None:
        """Close the panel connection when Home Assistant stops."""
        await hass.async_add_executor_job(controller.stop)

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop)
    )

    # Reload the entry so option changes (names, codes, zone types) take effect.
    entry.async_on_unload(entry.add_update_listener(update_listener))


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Unload a config entry."""
    _LOGGER.info("Unloading Crow IP Module entry: %s", entry.title)
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)

    runtime_data = getattr(entry, "runtime_data", None)
    if runtime_data is None:
        # Setup failed before the controller was created.
        return

    _LOGGER.info("Stopping Crow IP Module connection and releasing socket...")
    try:
        await hass.async_add_executor_job(runtime_data.controller.stop)
    except Exception as err:  # noqa: BLE001 - an unload must not raise
        _LOGGER.error("Error stopping controller during unload: %s", err)

    ir.async_delete_issue(hass, DOMAIN, CONNECTION_LOST_ISSUE_ID)


async def update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the integration after its options were changed."""
    _LOGGER.info("Options updated, reloading Crow IP Module integration...")
    await hass.config_entries.async_reload(entry.entry_id)
