"""Drive the Crow IP Module config + options flow and check translation coverage.

Runs without Home Assistant: only ``voluptuous`` (and a handful of HA stubs) are
needed. This exercises the real flow code paths and asserts that

* every schema field the flow renders has a label in ``strings.json``, and
* the data/options shape a finished flow produces matches what the entity
  platforms expect.

Run:  python -m pip install --target tests/vendor voluptuous
      python tests/verify_config_flow.py
"""

from __future__ import annotations

import asyncio
import enum
import json
import os
import pathlib
import sys
import types

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

# voluptuous is the only third-party dependency of the config flow. Look for it
# in the interpreter, then next to this script (e.g. `pip install --target`).
for candidate in (
    pathlib.Path(os.environ.get("CROW_VERIFY_LIBS", "")),
    pathlib.Path(__file__).resolve().parent / "vendor",
):
    if candidate.is_dir():
        sys.path.insert(0, str(candidate))

try:
    import voluptuous as vol  # noqa: E402
except ModuleNotFoundError:  # pragma: no cover - dependency hint
    raise SystemExit(
        "voluptuous is required: python -m pip install --target tests/vendor voluptuous"
    ) from None

FAILURES: list[str] = []


def check(label: str, condition: bool, extra: str = "") -> None:
    print(f"[{'PASS' if condition else 'FAIL'}] {label}{(' -> ' + extra) if extra and not condition else ''}")
    if not condition:
        FAILURES.append(label)


def _rejects(validator, value) -> bool:
    try:
        validator(value)
    except vol.Invalid:
        return True
    return False


def mod(name: str) -> types.ModuleType:
    m = types.ModuleType(name)
    sys.modules[name] = m
    return m


ha = mod("homeassistant")
ha_const = mod("homeassistant.const")
ha_core = mod("homeassistant.core")
ha_ce = mod("homeassistant.config_entries")
ha.config_entries = ha_ce

ha_const.CONF_HOST = "host"
ha_const.CONF_PORT = "port"
ha_const.CONF_TIMEOUT = "timeout"
ha_core.callback = lambda func: func


class FlowResultType(enum.StrEnum):
    FORM = "form"
    CREATE_ENTRY = "create_entry"
    ABORT = "abort"


class FlowHandler:
    """Small subset of data_entry_flow.FlowHandler."""

    def __init__(self) -> None:
        self.hass = types.SimpleNamespace(
            async_add_executor_job=lambda func, *args: asyncio.sleep(0, result=func(*args))
        )
        self._unique_id: str | None = None

    async def async_set_unique_id(self, unique_id: str) -> None:
        self._unique_id = unique_id

    def _abort_if_unique_id_configured(self) -> None:
        return None

    def _async_current_entries(self):
        return []

    def async_abort(self, *, reason: str, **kwargs):
        return {"type": FlowResultType.ABORT, "reason": reason}


class ConfigFlow(FlowHandler):
    """Minimal ConfigFlow: records forms and entries instead of the UI."""

    def __init_subclass__(cls, *, domain: str | None = None, **kwargs):
        super().__init_subclass__(**kwargs)
        cls.domain = domain

    def __init__(self) -> None:
        super().__init__()
        self.forms: dict[str, vol.Schema] = {}

    def async_show_form(self, *, step_id, data_schema, errors=None, **kwargs):
        # CrowConfigFlow overrides __init__ without calling super(), exactly like
        # the real integration does, so lazily create the recorder.
        self.forms = getattr(self, "forms", {})
        self.forms[step_id] = data_schema
        return {
            "type": FlowResultType.FORM,
            "step_id": step_id,
            "data_schema": data_schema,
            "errors": errors or {},
        }

    def async_create_entry(self, *, title, data, options=None):
        return {
            "type": FlowResultType.CREATE_ENTRY,
            "title": title,
            "data": data,
            "options": options,
        }


class OptionsFlow(FlowHandler):
    def __init__(self) -> None:
        super().__init__()
        self.forms: dict[str, vol.Schema] = {}
        self.config_entry = None

    def async_show_form(self, *, step_id, data_schema, errors=None, **kwargs):
        self.forms = getattr(self, "forms", {})
        self.forms[step_id] = data_schema
        return {
            "type": FlowResultType.FORM,
            "step_id": step_id,
            "data_schema": data_schema,
        }

    def async_create_entry(self, *, title=None, data):
        return {"type": FlowResultType.CREATE_ENTRY, "title": title, "data": data}


ha_ce.ConfigFlow = ConfigFlow
ha_ce.OptionsFlow = OptionsFlow
ha_ce.FlowResultType = FlowResultType


class ConfigEntry:
    """Marker type; the package __init__ only imports it for annotations."""


class Platform(enum.StrEnum):
    ALARM_CONTROL_PANEL = "alarm_control_panel"
    BINARY_SENSOR = "binary_sensor"
    BUTTON = "button"
    SENSOR = "sensor"
    SWITCH = "switch"


class EntityCategory(enum.StrEnum):
    DIAGNOSTIC = "diagnostic"


ha_ce.ConfigEntry = ConfigEntry
ha_const.Platform = Platform
ha_const.EntityCategory = EntityCategory
ha_const.EVENT_HOMEASSISTANT_STOP = "homeassistant_stop"
ha_core.Event = type("Event", (), {})
ha_core.HomeAssistant = type("HomeAssistant", (), {})


# The package __init__ pulls in the helper submodules, so they must resolve
# even though this script only drives the config flow.
ha_helpers = mod("homeassistant.helpers")
ha_helpers.__path__ = []
ha.helpers = ha_helpers


# Minimal stand-in for homeassistant.helpers.selector. It records the config so
# the harness can assert the translation key and the offered options, and it
# validates like the real selector so a bad payload is rejected here too.
class SelectSelectorConfig:
    def __init__(self, *, options, translation_key=None, **kwargs):
        self.options = list(options)
        self.translation_key = translation_key
        self.extra = kwargs


class SelectSelectorMode(enum.StrEnum):
    DROPDOWN = "dropdown"
    LIST = "list"


class SelectSelector:
    def __init__(self, config):
        self.config = config

    def __call__(self, value):
        if value not in self.config.options:
            raise vol.Invalid(f"{value!r} is not a valid option")
        return value


sel = mod("homeassistant.helpers.selector")
sel.SelectSelector = SelectSelector
sel.SelectSelectorConfig = SelectSelectorConfig
sel.SelectSelectorMode = SelectSelectorMode
ha_helpers.selector = sel

dr = mod("homeassistant.helpers.device_registry")
dr.DeviceInfo = dict
dr.ChildDeviceInfo = dict
dr.async_get = lambda hass: None
ha_helpers.device_registry = dr

ha_exc = mod("homeassistant.exceptions")


class ConfigEntryError(Exception):
    def __init__(self, *args, **kwargs):
        super().__init__(*args)


class HomeAssistantError(Exception):
    def __init__(self, *args, **kwargs):
        super().__init__(*args)


ha_exc.ConfigEntryError = ConfigEntryError
ha_exc.HomeAssistantError = HomeAssistantError
ha.exceptions = ha_exc

ir = mod("homeassistant.helpers.issue_registry")
ir.IssueSeverity = types.SimpleNamespace(WARNING="warning", ERROR="error")
ir.async_create_issue = lambda *args, **kwargs: None
ir.async_delete_issue = lambda *args, **kwargs: None
ha_helpers.issue_registry = ir

disp = mod("homeassistant.helpers.dispatcher")
disp.async_dispatcher_connect = lambda *args, **kwargs: (lambda: None)
disp.async_dispatcher_send = lambda *args, **kwargs: None
ep = mod("homeassistant.helpers.entity_platform")
ep.AddConfigEntryEntitiesCallback = object
ent = mod("homeassistant.helpers.entity")
ent.Entity = type("Entity", (), {})
comp = mod("homeassistant.components")
comp.__path__ = []
ha.components = comp

INTEGRATION = REPO / "custom_components"
sys.path.insert(0, str(INTEGRATION.parent))
from custom_components.crowipmodule import config_flow as cf  # noqa: E402

STRINGS = json.loads((INTEGRATION / "crowipmodule" / "strings.json").read_text(encoding="utf-8"))


def schema_keys(schema: vol.Schema) -> list[str]:
    return [str(getattr(key, "schema", key)) for key in schema.schema]


def translation_keys(section: str, step: str) -> set[str]:
    return set(STRINGS.get(section, {}).get("step", {}).get(step, {}).get("data", {}).keys())


def validator_for(schema: vol.Schema, key: str):
    """Return the validator declared for ``key`` in a schema, or None."""
    for marker, value in schema.schema.items():
        if str(getattr(marker, "schema", marker)) == key:
            return value
    return None


async def drive_config_flow() -> dict:
    flow = cf.CrowConfigFlow()
    flow.hass = types.SimpleNamespace(
        async_add_executor_job=lambda func, *args: asyncio.sleep(0, result=True)
    )

    # Patch the TCP probe so the flow can be driven offline.
    cf._test_connection = lambda host, port, timeout: True

    result = await flow.async_step_user()
    check("user step renders", result["type"] is FlowResultType.FORM)
    user_keys = schema_keys(result["data_schema"])
    check(
        "user step has all connection keys",
        {"host", "port", "keepalive_interval", "timeout", "firmware_version",
         "number_of_areas", "number_of_zones", "number_of_outputs",
         "arm_sequence"} <= set(user_keys),
        str(user_keys),
    )
    check(
        "user step labels are translated",
        set(user_keys) <= translation_keys("config", "user"),
        str(set(user_keys) - translation_keys("config", "user")),
    )

    arm_selector = validator_for(result["data_schema"], "arm_sequence")
    check(
        "arm_sequence renders as a select selector",
        isinstance(arm_selector, SelectSelector),
        type(arm_selector).__name__,
    )
    check(
        "arm_sequence selector offers every supported mode",
        sorted(arm_selector.config.options) == sorted(cf.ARM_SEQUENCES),
        str(arm_selector.config.options),
    )
    check(
        "arm_sequence selector uses a translation key",
        arm_selector.config.translation_key == "arm_sequence",
        str(arm_selector.config.translation_key),
    )
    check(
        "arm_sequence rejects an unknown mode",
        _rejects(arm_selector, "not_a_mode"),
    )
    check(
        "arm_sequence accepts both documented modes",
        all(arm_selector(mode) == mode for mode in cf.ARM_SEQUENCES),
    )

    keepalive_validator = validator_for(result["data_schema"], "keepalive_interval")
    check(
        "the keep-alive field is present",
        keepalive_validator is not None,
        str(keepalive_validator),
    )
    check(
        "the keep-alive default matches the driver's own interval",
        cf.DEFAULT_KEEPALIVE == 30,
        str(cf.DEFAULT_KEEPALIVE),
    )
    check(
        "a keep-alive the driver cannot use is rejected",
        _rejects(keepalive_validator, 0) and _rejects(keepalive_validator, 100000),
        str(keepalive_validator),
    )
    check(
        "the default and a user-chosen keep-alive are accepted",
        not _rejects(keepalive_validator, cf.DEFAULT_KEEPALIVE)
        and not _rejects(keepalive_validator, 120),
    )
    check(
        "the config flow stores the current entry version",
        cf.CrowConfigFlow.VERSION == cf.CONFIG_ENTRY_VERSION,
        str(cf.CrowConfigFlow.VERSION),
    )

    payload = {
        "host": "192.168.1.50",
        "port": 5002,
        "keepalive_interval": 300,
        "timeout": 10,
        "firmware_version": "Ver 2.10.3628 2017",
        "arm_sequence": "command_then_keypad",
        "number_of_areas": 2,
        "number_of_outputs": 2,
        "number_of_zones": 5,
    }
    result = await flow.async_step_user(payload)
    check("areas step follows the user step", result["step_id"] == "areas", result["step_id"])
    area_keys = schema_keys(result["data_schema"])
    check("areas step labels translated", set(area_keys) <= translation_keys("config", "areas"),
          str(set(area_keys) - translation_keys("config", "areas")))

    result = await flow.async_step_areas({"area_1_name": "House", "area_1_code": "1234",
                                          "area_2_name": "Garage", "area_2_code": ""})
    check("outputs step follows areas", result["step_id"] == "outputs", result["step_id"])
    output_keys = schema_keys(result["data_schema"])
    check("outputs step labels translated", set(output_keys) <= translation_keys("config", "outputs"),
          str(set(output_keys) - translation_keys("config", "outputs")))

    result = await flow.async_step_outputs({"output_1_name": "Gate", "output_2_name": "Siren"})
    check("zones step follows outputs", result["step_id"] == "zones", result["step_id"])

    # All configured zones live in this one step: there is no page counter that a
    # form submission could get out of sync with.
    zone_keys = set(schema_keys(result["data_schema"]))
    check(
        "all zones render in a single step",
        zone_keys == {f"zone_{i}_{f}" for i in range(1, 6) for f in ("name", "type", "area")},
        str(sorted(zone_keys)),
    )

    zone_area_selector = validator_for(result["data_schema"], "zone_4_area")
    check(
        "the zone area renders as a select selector",
        isinstance(zone_area_selector, SelectSelector),
        type(zone_area_selector).__name__,
    )
    check(
        "the zone area selector offers Area A and Area B",
        list(zone_area_selector.config.options) == ["1", "2"],
        str(zone_area_selector.config.options),
    )
    check(
        "the zone area selector uses a translation key",
        zone_area_selector.config.translation_key == cf.ZONE_AREA_SELECTOR,
        str(zone_area_selector.config.translation_key),
    )

    zone_selector = validator_for(result["data_schema"], "zone_4_type")
    check(
        "the zone type renders as a select selector",
        isinstance(zone_selector, SelectSelector),
        type(zone_selector).__name__,
    )
    check(
        "the zone type selector offers every supported type",
        sorted(zone_selector.config.options) == sorted(cf.ZONE_TYPES),
        str(zone_selector.config.options),
    )
    check(
        "the zone type selector uses a translation key",
        zone_selector.config.translation_key == cf.ZONE_TYPE_SELECTOR,
        str(zone_selector.config.translation_key),
    )
    check("the zone type selector rejects an unknown type", _rejects(zone_selector, "elevator"))
    check(
        "the zone type selector accepts every supported type",
        all(zone_selector(zone_type) == zone_type for zone_type in cf.ZONE_TYPES),
    )

    all_zone_labels = translation_keys("config", "zones")
    check(
        "every rendered zone field has a label",
        zone_keys <= all_zone_labels,
        str(zone_keys - all_zone_labels),
    )
    check("zone types cover all supported classes",
          set(cf.ZONE_TYPES) == {"window", "motion", "door", "smoke", "gas", "co", "tamper", "safety"},
          str(cf.ZONE_TYPES))

    entered = {
        1: ("Front Door", "door"),
        2: ("Kitchen", "motion"),
        3: ("Window", "window"),
        4: ("Smoke", "smoke"),
        5: ("Office", "gas"),
    }
    result = await flow.async_step_zones(
        {
            key: value
            for index, (name, zone_type) in entered.items()
            for key, value in (
                (f"zone_{index}_name", name),
                (f"zone_{index}_type", zone_type),
                (f"zone_{index}_area", "2" if index == 5 else "1"),
            )
        }
    )
    check("flow finishes after the zone step", result["type"] is FlowResultType.CREATE_ENTRY,
          str(result["type"]))
    stored = result["options"]["zones"]
    check(
        "every zone keeps the type it was entered with",
        {key: value["type"] for key, value in stored.items()}
        == {str(index): zone_type for index, (_, zone_type) in entered.items()},
        str({key: value["type"] for key, value in stored.items()}),
    )
    check(
        "every zone keeps the name it was entered with",
        {key: value["name"] for key, value in stored.items()}
        == {str(index): name for index, (name, _) in entered.items()},
        str({key: value["name"] for key, value in stored.items()}),
    )
    check("firmware_date derived from profile",
          result["data"]["firmware_date"] == cf.FIRMWARE_PROFILES["Ver 2.10.3628 2017"],
          result["data"].get("firmware_date"))
    check(
        "every zone keeps the area it was entered with",
        {key: value.get("area") for key, value in stored.items()}
        == {str(index): ("2" if index == 5 else "1") for index in entered},
        str({key: value.get("area") for key, value in stored.items()}),
    )
    return result


async def drive_options_flow(created: dict) -> None:
    class FakeEntry:
        pass

    entry = FakeEntry()
    entry.entry_id = "entry-1"
    entry.title = "192.168.1.50"
    entry.data = created["data"]
    entry.options = created["options"]

    flow = cf.CrowConfigFlow.async_get_options_flow(entry)
    check("options flow is an OptionsFlow", isinstance(flow, cf.CrowOptionsFlowHandler))

    flow.hass = types.SimpleNamespace(
        async_add_executor_job=lambda func, *args: asyncio.sleep(0, result=True),
        config_entries=types.SimpleNamespace(
            async_update_entry=lambda entry, **kwargs: None
        ),
    )
    flow.config_entry = entry

    result = await flow.async_step_init()
    check("options init step renders", result["step_id"] == "init")
    init_keys = set(schema_keys(result["data_schema"]))
    check("options init labels translated", init_keys <= translation_keys("options", "init"),
          str(init_keys - translation_keys("options", "init")))

    result = await flow.async_step_init(dict(entry.data))
    check("options areas step follows init", result["step_id"] == "areas", result["step_id"])
    check("options areas labels translated",
          set(schema_keys(result["data_schema"])) <= translation_keys("options", "areas"))

    result = await flow.async_step_areas({"area_1_name": "House", "area_1_code": "1234",
                                          "area_2_name": "Garage", "area_2_code": ""})
    check("options outputs step follows areas", result["step_id"] == "outputs", result["step_id"])
    result = await flow.async_step_outputs({"output_1_name": "Gate", "output_2_name": "Siren"})
    check("options zones step follows outputs", result["step_id"] == "zones", result["step_id"])
    check(
        "options zones labels translated",
        set(schema_keys(result["data_schema"])) <= translation_keys("options", "zones"),
        str(set(schema_keys(result["data_schema"])) - translation_keys("options", "zones")),
    )

    # Only the touched zone is part of the submitted form; the rest must survive.
    result = await flow.async_step_zones({"zone_2_name": "Kitchen", "zone_2_type": "door"})
    check("options flow finishes after the zone step",
          result["type"] is FlowResultType.CREATE_ENTRY, str(result["type"]))
    stored = result["data"]["zones"]
    check("options flow stores the changed zone type", stored["2"]["type"] == "door",
          str(stored.get("2")))
    check(
        "options flow keeps zones that were not part of the form",
        {key: value["type"] for key, value in stored.items()}
        == {"1": "door", "2": "door", "3": "window", "4": "smoke", "5": "gas"},
        str({key: value["type"] for key, value in stored.items()}),
    )
    check(
        "options flow keeps zone-to-area mappings that were not part of the form",
        {key: value.get("area") for key, value in stored.items()}
        == {"1": "1", "2": "1", "3": "1", "4": "1", "5": "2"},
        str({key: value.get("area") for key, value in stored.items()}),
    )


async def main() -> None:
    created = await drive_config_flow()
    print("\n== Created entry shape ==")
    check("title is the host", created["title"] == "192.168.1.50")
    check("area options stored", created["options"]["areas"]["1"]["name"] == "House")
    check("output options stored", created["options"]["outputs"]["2"]["name"] == "Siren")
    check("zone options stored", created["options"]["zones"]["4"]["type"] == "smoke")
    check("arm sequence stored in entry.data",
          created["data"].get("arm_sequence") == "command_then_keypad",
          str(created["data"].get("arm_sequence")))
    check("default arm sequence is command then keypad",
          cf.DEFAULT_ARM_SEQUENCE == "command_then_keypad",
          str(cf.DEFAULT_ARM_SEQUENCE))

    print("\n== Options flow ==")
    await drive_options_flow(created)

    print("\n== Translation file parity ==")
    en = json.loads((INTEGRATION / "crowipmodule" / "translations" / "en.json").read_text(encoding="utf-8"))
    check("translations/en.json matches strings.json", en == STRINGS)

    option_labels = STRINGS.get("selector", {}).get("arm_sequence", {}).get("options", {})
    check(
        "strings.json labels every arm sequence option",
        set(option_labels) == set(cf.ARM_SEQUENCES) and all(option_labels.values()),
        str(option_labels),
    )

    zone_labels = STRINGS.get("selector", {}).get(cf.ZONE_TYPE_SELECTOR, {}).get("options", {})
    check(
        "strings.json labels every zone type option",
        set(zone_labels) == set(cf.ZONE_TYPES) and all(zone_labels.values()),
        str(zone_labels),
    )

    for lang in ("de", "es", "fr", "it"):
        data = json.loads(
            (INTEGRATION / "crowipmodule" / "translations" / f"{lang}.json").read_text(encoding="utf-8")
        )
        missing = {
            f"{section}.step.{step}"
            for section in ("config", "options")
            for step in STRINGS.get(section, {}).get("step", {})
            if step not in data.get(section, {}).get("step", {})
        }
        check(f"{lang}.json covers every step", not missing, str(missing))

        lang_options = data.get("selector", {}).get("arm_sequence", {}).get("options", {})
        check(
            f"{lang}.json translates every arm sequence option",
            set(lang_options) == set(cf.ARM_SEQUENCES) and all(lang_options.values()),
            str(lang_options),
        )
        lang_zone_labels = data.get("selector", {}).get(cf.ZONE_TYPE_SELECTOR, {}).get("options", {})
        check(
            f"{lang}.json translates every zone type option",
            set(lang_zone_labels) == set(cf.ZONE_TYPES) and all(lang_zone_labels.values()),
            str(lang_zone_labels),
        )
        check(
            f"{lang}.json labels the arm_sequence field in both steps",
            "arm_sequence" in data.get("config", {}).get("step", {}).get("user", {}).get("data", {})
            and "arm_sequence" in data.get("options", {}).get("step", {}).get("init", {}).get("data", {}),
        )

        check(
            f"{lang}.json translates the zone area selector",
            set(data.get("selector", {}).get(cf.ZONE_AREA_SELECTOR, {}).get("options", {}))
            == {"1", "2"},
        )
        for platform in ("binary_sensor", "sensor", "button"):
            translated = data.get("entity", {}).get(platform, {})
            check(
                f"{lang}.json translates every {platform} entity",
                set(translated) == set(STRINGS.get("entity", {}).get(platform, {}))
                and all(value.get("name") for value in translated.values()),
                str(set(translated) ^ set(STRINGS.get("entity", {}).get(platform, {}))),
            )
        translated_exceptions = data.get("exceptions", {})
        check(
            f"{lang}.json translates every exception",
            set(translated_exceptions) == set(STRINGS.get("exceptions", {}))
            and all(value.get("message") for value in translated_exceptions.values()),
        )
        check(
            f"{lang}.json translates the connection_lost repair issue",
            set(data.get("issues", {}).get("connection_lost", {})) == {"title", "description"}
            and all(data["issues"]["connection_lost"].values()),
        )


if __name__ == "__main__":
    asyncio.run(main())
    print("\n" + "=" * 40)
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S):")
        for item in FAILURES:
            print(f"  - {item}")
        sys.exit(1)
    print("ALL CHECKS PASSED")
