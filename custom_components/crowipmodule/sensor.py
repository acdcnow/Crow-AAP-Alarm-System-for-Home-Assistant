"""Support for Crow IP Module text sensors."""

from __future__ import annotations

import logging

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    CONF_AREAS,
    CONF_NUM_AREAS,
    DEFAULT_NUM_AREAS,
    DEVICE_NAME,
    SIGNAL_AREA_UPDATE,
    SIGNAL_CONNECTION_UPDATE,
    SIGNAL_SYSTEM_UPDATE,
)
from .device import CrowRuntimeData, build_device_info
from .entity import CrowConnectionEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Crow IP Module text sensors."""
    runtime_data: CrowRuntimeData = entry.runtime_data
    controller = runtime_data.controller
    host = entry.data[CONF_HOST]

    _LOGGER.info("Setting up Crow Text Sensors")

    configured_areas = entry.options.get(CONF_AREAS, {})
    num_areas = len(configured_areas) or entry.data.get(CONF_NUM_AREAS, DEFAULT_NUM_AREAS)

    area_labels = ["A", "B", "C", "D"]
    entities = [CrowSystemSensor(runtime_data, host)]
    for i in range(1, num_areas + 1):
        area_data = configured_areas.get(str(i), {})
        area_name = area_data.get("name") or (f"Area {area_labels[i - 1]}" if i <= len(area_labels) else f"Area {i}")
        entities.append(
            CrowAlarmZoneSensor(runtime_data, host, i, area_name)
        )

    async_add_entities(entities, False)


class CrowBaseTextSensor(CrowConnectionEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, runtime_data: CrowRuntimeData, host: str) -> None:
        self._runtime_data = runtime_data
        self._controller = runtime_data.controller
        self._host = host

    @property
    def device_info(self) -> DeviceInfo:
        return build_device_info(
            name=DEVICE_NAME,
            host=self._host,
            sw_version=self._runtime_data.firmware,
        )


class CrowSystemSensor(CrowBaseTextSensor):
    """Representation of the Crow Alarm System Status Text."""

    def __init__(self, runtime_data, host) -> None:
        super().__init__(runtime_data, host)
        self._attr_translation_key = "system_status"
        self._attr_unique_id = "crow_system_status_text"
        self._attr_icon = "mdi:shield-home"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_SYSTEM_UPDATE, self._update_callback)
        )
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_AREA_UPDATE, self._update_callback)
        )
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_CONNECTION_UPDATE, self._connection_callback)
        )

    @property
    def native_value(self) -> str:
        """Aggregate the area states and the system flags into one status.

        The area flags live in ``area_state``, not ``system_state``: reading them
        from ``system_state`` made this sensor report *Ready* while an area was
        in alarm and never report *Armed*.
        """
        areas = [
            area.get("status", {})
            for area in self._controller.area_state.values()
        ]
        if any(status.get("alarm") for status in areas):
            return "ALARM"
        if any(status.get("armed") for status in areas):
            return "Armed Away"
        if any(status.get("stay_armed") for status in areas):
            return "Armed Stay"
        if any(status.get("exit_delay") for status in areas):
            return "Exit Delay"
        if any(status.get("stay_exit_delay") for status in areas):
            return "Stay Exit Delay"

        status = self._controller.system_state.get("status", {})
        if not status.get("mains", True):
            return "Power Failure"
        if not status.get("battery", True):
            return "Low Battery"
        return "Ready"

    @callback
    def _update_callback(self, _data=None) -> None:
        self.async_write_ha_state()


class CrowAlarmZoneSensor(CrowBaseTextSensor):
    """Show which zone triggered the last alarm in an area."""

    def __init__(self, runtime_data, host, area_num, area_name) -> None:
        super().__init__(runtime_data, host)
        self._area_num = area_num
        self._attr_translation_key = "last_alarm"
        self._attr_translation_placeholders = {"area": area_name}
        self._attr_unique_id = f"crow_alarm_zone_area_{area_num}"
        self._attr_icon = "mdi:alert-circle-check-outline"
        
    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_AREA_UPDATE, self._update_callback)
        )
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_CONNECTION_UPDATE, self._connection_callback)
        )

    @property
    def native_value(self) -> str:
        area = self._controller.area_state.get(self._area_num, {})
        status = area.get("status", {})
        alarm_zone = status.get("alarm_zone", "")
        
        if alarm_zone:
            return f"Zone {alarm_zone}"
        return "None"

    @callback
    def _update_callback(self, area) -> None:
        target_area = "A" if self._area_num == 1 else "B"
        if area is None or area == target_area:
            self.async_write_ha_state()
