# Crow/AAP IP Module — reliability, performance, and Home Assistant 2026.12 plan

Status: planning document, not implemented yet.
Scope: `custom_components/crowipmodule`, release process, CI, and tests.
Target installation: Crow Runner 8/16 with IP module, firmware `Ver 2.10.3628 2017 Oct 20 09:48:43`, one area.

---

## 1. Executive summary

### 1.1 The version confusion

The repository has never published a `2.2.1` or `2.2.1b1`. The only `2.2.x`
versions are:

| Version | Tag | Commit | Date | Manifest | Behaviour |
| --- | --- | --- | --- | --- | --- |
| first `2.2.0` build | none | `5feae84` | 2026-10-10 19:44 | `2.2.0` | pre-fix connection handling |
| `2.2.0b1` | `2.2.0b1` | `1c819a4` | 2026-10-14 00:05 | `2.2.0b1` | contains the connection fix |
| current `2.2.0` | `2.2.0` | `416d5b6` | 2026-10-14 07:53 | `2.2.0` | same code as `2.2.0b1` plus docs/tests |

The `2.2.0` tag was moved from the 2026-10-10 build to the 2026-10-14 build
without a version bump. The Marketplace compares the manifest version (`2.2.0`) with the
installed version (`2.2.0`) and therefore never offers the fixed build to users
who installed between 2026-10-10 and 2026-10-14.

`git diff 5feae84 1c819a4` contains the connection fix. `git diff 1c819a4
416d5b6` touches only documentation, tests, dashboard files, and the manifest
description — no functional driver code.

### 1.2 What the fix changed

- Keep-alive default changed from 300 s to 30 s, with a config-entry migration.
- A repeated state line is dropped in the driver, so a full `STATUS` dump does
  not rewrite every entity.
- A link that heals on the first immediate retry is not reported as a
  disconnect.
- A failed reconnect attempt no longer sends a second “disconnected” signal.
- The redundant “refresh everything 2 s after connect” broadcast was removed.

### 1.3 What is still missing

The current code is still not “super reliable”:

1. There is no receive watchdog. A half-open TCP connection keeps the
   integration `connected` forever.
2. Commands are sent with a blocking `sendall` from the Home Assistant event
   loop.
3. Disarm failures are silent, and output switches update optimistically even
   when the send failed.
4. The area alarm state is wrong when multiple zones are in alarm, and a zone
   alarm marks both areas.
5. The System Status text sensor reads `system_state` for area keys, so it never
   reports `ALARM` or `Armed`.
6. User codes are written to the log in `KEYS <code>E` form.
7. Startup and unload sleep 2 s each, and `stop()` does not join the worker
   thread.
8. Unique IDs and device identifiers are global, so a second config entry would
   collide.
9. Entity names are hard-coded English; only the config flow is translated.
10. Home Assistant 2026.12 deprecates `**device_info` unpacking and expects
    Marketplace metadata (`categories`, `connectivity`).

### 1.4 Recommended sequence

| Release | Content | Why |
| --- | --- | --- |
| `2.2.1` | current `master` code, manifest bumped only | unblocks every user stranded on the first `2.2.0` build |
| `2.3.0` | Phase 1 reliability work | removes the remaining state-loss and silent-command paths |
| `2.4.0` | Phase 2 Home Assistant 2026.12 / Marketplace work | forward compatibility and discoverability |
| `3.0.0` | Phase 3 asyncio transport | removes event-loop blocking and thread shutdown races |

### 1.5 Issue index

Effort: S = under half a day, M = half a day to two days, L = more than two
days. Estimates are rough and assume one developer familiar with the code.

| ID | Title | Priority | Effort | Depends on |
| --- | --- | --- | --- | --- |
| A1 | Publish `2.2.1` as a re-release | P0 | S | — |
| A2 | CI guard: manifest version equals tag | P1 | S | A1 |
| A3 | Release checklist | P2 | S | — |
| B1 | Receive watchdog | P1 | M | — |
| B2 | TCP keep-alive | P1 | S | B1 |
| B3 | Reconnect supervisor | P1 | M | B1 |
| B4 | Thread join and remove 2 s sleeps | P1 | S | — |
| B5 | Diagnostics and counters | P2 | S | B1, B3 |
| B6 | Repair issue after repeated failures | P2 | S | B3 |
| B7 | Rate-limited logging | P2 | S | — |
| C1 | Controller send methods return `bool` | P1 | S | — |
| C2 | Entities fail loud | P1 | M | C1 |
| C3 | Remove optimistic output state | P1 | S | C1 |
| C4 | Minimum inter-command spacing | P2 | S | — |
| C5 | Redact user codes in logs | P1 | S | — |
| C6 | Optional command confirmation | P2 | M | C2, H1 |
| D1 | Per-area alarmed-zone set | P1 | M | — |
| D2 | Zone-to-area mapping | P1/P2 | M | D1 |
| D3 | System Status sensor aggregates areas | P1 | S | — |
| D4 | Alarm panel `alarm_zones` attribute | P2 | S | D1 |
| D5 | Alarm model tests | P1 | M | D1, D2, D3 |
| E1 | Full-match parsing | P2 | S | — |
| E2 | Bounded receive buffer | P2 | S | — |
| E3 | Unknown-line logging | P2 | S | — |
| E4 | Golden replay tests | P2 | M | capture |
| E5 | Event memory | P3 | M | — |
| F1 | `DeviceInfo` dataclass and `async_get_or_create_from_info` | P2 | S | — |
| F2 | Child device for `Crow Alarm Sensors` | P2 | M | F1 |
| F3 | Config entry functions return `None` | P2 | M | — |
| F4 | Manifest and Marketplace metadata | P2 | S | F3 |
| F5 | Entity translations | P2 | M | — |
| F6 | Remove legacy `async_setup` | P3 | S | — |
| F7 | Real Home Assistant test harness | P2 | L | F3, F5 |
| F8 | hassfest and Marketplace manifest check | P2 | S | F4, F5 |
| G1 | Decide single-instance vs multi-panel | P1 | decision | — |
| G2 | Scope unique IDs and identifiers | P2 | L | G1 |
| G3 | Multi-entry registry tests | P2 | M | G2 |
| H1 | Transport abstraction | P2 | L | B1–B4 |
| H2 | Asyncio supervisor | P2 | L | H1 |
| H3 | Asyncio command writer | P2 | M | H1 |
| H4 | Remove thread and executor hops | P2 | L | H2, H3 |
| H5 | Replay and benchmark | P2 | M | H4 |
| H6 | Rollout and rollback | P2 | S | H5 |

---

## 2. Current architecture

```
TCP socket (port 5002)
        │
        ▼
CrowIPModuleClient (thread, blocking socket)
  - _run_loop: connect → listen → reconnect
  - _listen_loop: recv(1024), split lines, _dispatch_line
  - handlers mutate CrowIPAlarmPanel state
  - callbacks → hass.loop.call_soon_threadsafe
        │
        ▼
CrowIPAlarmPanel (shared state object)
  - system_state, area_state, zone_state, output_state
        │
        ▼
dispatcher signals
  SIGNAL_ZONE_UPDATE, SIGNAL_AREA_UPDATE, SIGNAL_SYSTEM_UPDATE,
  SIGNAL_OUTPUT_UPDATE, SIGNAL_CONNECTION_UPDATE
        │
        ▼
entity platforms (alarm_control_panel, binary_sensor, sensor, switch, button)
```

Strengths:

- Local TCP, push only, no cloud and no polling.
- A repeated status line is not forwarded; idle `STATUS` probes produce no state
  writes.
- One reconnect retry is absorbed before availability changes.
- Config entry migration normalises the legacy 300 s keep-alive.

Weaknesses:

- Connection health is inferred only from socket errors and `sendall` failures.
- The transport thread is not joined on unload.
- Commands share the socket with the driver and are sent synchronously from the
  event loop.
- The alarm model treats all zones as belonging to all areas.
- The parser is prefix-matched and the receive buffer is unbounded.

---

## 3. Target architecture

### 3.1 Short term (`2.3.0`, thread retained)

```
CrowIPModuleClient thread
  - connect / listen / reconnect
  - last_rx, probe_sent_at
  - watchdog: if a STATUS probe has no reply within probe_timeout → drop socket
  - SO_KEEPALIVE enabled
  - exponential backoff with jitter, base 2 s, max 30 s, one immediate retry
  - stop(): close socket + join thread with timeout
```

Entities continue to use dispatcher signals. Commands are handed to the driver
through a small command queue or `hass.async_add_executor_job`, so the event
loop never blocks on `sendall`.

### 3.2 Long term (`3.0.0`, asyncio native)

```
asyncio supervisor task
  - asyncio.open_connection()
  - read loop with buffer + line parser
  - keep-alive task and watchdog
  - reconnect with jittered backoff
  - command writer with minimum inter-command spacing
        │
        ▼
CrowIPAlarmPanel (state model, unchanged)
        │
        ▼
dispatcher signals (unchanged)
```

Entities `await` controller methods (`async_arm_away`, `async_disarm`, …).
No worker thread, no `call_soon_threadsafe`, no executor hops.

---

## 4. Service-level objectives

These are targets for the integration, not guarantees about the 2017 firmware.

| Metric | Current | Target | Phase |
| --- | --- | --- | --- |
| Idle recorder writes | 0 | 0 | already |
| Availability change on a < 5 s blip | none | none | already |
| Half-open connection detection | never | ≤ 45 s | 2.3.0 |
| Half-open connection detection, aggressive | never | ≤ 20 s | 3.0.0 |
| Reconnect after link restore | 10–60 s | ≤ 2 s | 2.3.0 |
| Integration reload | ~4 s | < 1 s | 2.3.0 |
| Startup to first connection attempt | ~2 s | < 100 ms | 2.3.0 |
| Command send blocks the event loop | up to 5 s | never | 2.3.0 |
| Local command send | immediate | < 50 ms | 2.3.0 |
| Zone event to HA state | panel-dependent | < 250 ms | already |
| Silent command failure | possible | never | 2.3.0 |

The firmware is the hard limit: if the IP module itself freezes, the
integration can detect it and report it, but only a power cycle of the module
can recover it. A user-side automation that power-cycles the module when the
integration reports a repair issue is the practical last resort.

---

## 5. Work breakdown

Each item is written so it can be copied into a GitHub issue. Priorities:
P0 = blocks a release, P1 = reliability, P2 = quality/compatibility,
P3 = nice to have.

### EPIC A — release integrity

#### A1. Publish `2.2.1` as a re-release of the fixed code — P0

- Bump `custom_components/crowipmodule/manifest.json` to `2.2.1`.
- Update `README.md`, `info.md`, and `CHANGELOG.md` version references.
- Create tag `2.2.1` on the release commit and a GitHub release.
- Do not change functional code in this release.

Acceptance criteria:

- The Marketplace offers `2.2.1` to users on any `2.2.0` build.
- `manifest.version` equals the tag.
- The release notes explain that `2.2.1` is the fixed `2.2.0` build and that
  `2.2.0b1` users are already on equivalent code.

#### A2. CI guard: manifest version must equal the tag — P1

- Add a workflow triggered on tag pushes.
- Fail if `manifest.version` does not equal `github.ref_name`.
- Fail if the tag is not on the commit being released.

#### A3. Release checklist — P2

- Never move a published tag.
- Every release bumps the manifest version.
- Every release states the minimum Home Assistant version.
- Every release updates the changelog in the same commit as the manifest.

---

### EPIC B — connection reliability

#### B1. Receive watchdog — P1

Problem: a peer that accepts the socket and then stops replying keeps
`_is_connected` and `_reported_connected` true forever.

Implementation:

- Track `self._last_rx = time.monotonic()` on every `recv` that returns data.
- Track `self._probe_sent_at` when a `STATUS` probe is sent.
- In the `socket.timeout` branch of `_listen_loop`, if
  `now - probe_sent_at >= probe_timeout` and `last_rx < probe_sent_at`, log a
  warning, set `_is_connected = False`, close the socket, and let `_run_loop`
  reconnect.
- Suggested `probe_timeout = max(10, min(30, keepalive / 2))`.
- Expose the timeout in diagnostics.

Acceptance criteria:

- A fake peer that never replies is detected within `keepalive +
  probe_timeout`.
- The connection callback fires `False` exactly once.
- On a live panel, a normal idle period never triggers the watchdog.

#### B2. TCP keep-alive — P1

- Set `SO_KEEPALIVE` on the socket after connect.
- On platforms that support it, set `TCP_KEEPIDLE=30`, `TCP_KEEPINTVL=10`,
  `TCP_KEEPCNT=3`; guard with `hasattr`.
- Keep the application watchdog as the primary mechanism.

#### B3. Reconnect supervisor — P1

- Base delay 2 s, maximum 30 s, full jitter.
- Allow at most one immediate retry after a link that was stable for at least
  5 s.
- Count consecutive immediate retries; after two, go through the backoff.
- Reset the backoff after a connection has been stable for 60 s.
- Log one info line per real transition, debug for retries.

Acceptance criteria:

- A link that drops and returns immediately produces no availability change.
- A panel that accepts and immediately drops cannot be hammered.
- Repeated drops after 6 s do not loop without delay.

#### B4. Thread join and removal of 2 s sleeps — P1

- `stop()`: set `_running = False`, `_wakeup.set()`, close the socket, join the
  thread with a 5 s timeout, log a warning if the thread is still alive.
- Remove `await asyncio.sleep(2.0)` from `async_setup_entry`.
- Remove `await asyncio.sleep(2.0)` from `async_unload_entry`.
- Keep the stop handler idempotent.

Acceptance criteria:

- Reload completes in under 1 s on a local panel.
- No old client thread survives an unload.
- A rapid reload loop does not produce overlapping connections.

#### B5. Diagnostics and counters — P2

Add to `diagnostics.py`:

- `connected` (reported), `socket_connected` (raw)
- `last_rx`, `last_connect`, `connected_since`
- `reconnect_count`, `failed_connect_count`
- `keepalive`, `probe_timeout`
- `rx_lines`, `unhandled_lines`

#### B6. Repair issue after repeated failures — P2

- After 5 consecutive failed connect attempts, create a repair issue
  `connection_lost` with a translated message.
- Delete it on the next successful connection.
- Do not create a new issue on every retry.

#### B7. Rate-limited logging — P2

- First connection failure at warning, subsequent failures at debug.
- One info line per connect, not one per retry.
- Include host/port, not the user code.

---

### EPIC C — command safety

#### C1. Controller send methods return `bool` — P1

- `CrowIPAlarmPanel.arm_away`, `arm_stay`, `disarm`, `send_keypress`,
  `panic_alarm`, `command_output`, `toggle_chime`, `relay_on` return the result
  of the underlying client call.
- `CrowIPModuleClient.arm_away`, etc. return `send_command(...)`.

#### C2. Entities fail loud — P1

- `CrowAlarmPanel.async_alarm_disarm` / `arm_home` / `arm_away` / `trigger`:
  raise `HomeAssistantError` when the controller reports a failed send.
- `CrowOutput.async_turn_on` / `async_turn_off`: raise on failure.
- `CrowChimeButton.async_press`, `CrowRelayButton.async_press`: raise on
  failure.
- Add translated error messages.

Acceptance criteria:

- Disarming while disconnected shows an error in the UI.
- No entity changes state when the command was not sent.

#### C3. Remove optimistic output state — P1

- Do not set `_is_on` before the send succeeds.
- Prefer echo-driven state: wait for `OO`/`OC` from the panel.
- If optimistic feedback is kept, only apply it after a successful send, and
  let the echo correct it.

#### C4. Minimum inter-command spacing — P2

- Restore the old asyncio client’s 250 ms minimum spacing between commands.
- Insert a 250 ms gap between the arm command and the `KEYS <code>E` follow-up.
- Add a 250 ms gap between `KEYS` and the `STATUS` refresh in `disarm`.
- Make the gap a module constant; do not expose it in the UI initially.

Acceptance criteria:

- Arm/disarm works on the 2017 firmware with the default gap.
- No command is sent while another is in flight.

#### C5. Redact user codes in logs — P1

- Add a `_redact_command(data)` helper.
- `KEYS 1234E` → `KEYS ****E`; keep the length or use a fixed mask.
- Apply it to the “Cannot send”, “TX”, and “Failed to send” log lines.
- Add a test that asserts the raw code never appears in a log record.

#### C6. Optional command confirmation — P2

- After arm/disarm, wait up to 5 s for the expected area state
  (`AA`/`SA`/`DA`/`EAA`/`ESA`).
- If not confirmed, raise `HomeAssistantError` or log a warning.
- This is easier in the asyncio transport; schedule for `3.0.0` if it
  complicates `2.3.0`.

---

### EPIC D — alarm model correctness

#### D1. Per-area alarmed-zone set — P1

Problem: `handle_zone_state_change` clears the area alarm on any `ZR`, even if
another zone is still in alarm.

Implementation:

- Add `alarm_zones: set[int]` per area in `StatusState.get_initial_area_state`.
- On `ZA<n>`: add `n` to the mapped area’s set, set `alarm=True`,
  set `alarm_zone` to the newest zone.
- On `ZR<n>`: remove `n` from the set; only when the set is empty set
  `alarm=False` and `alarm_zone=""`.
- On `DA`/`DB`: clear the set for that area.

Acceptance criteria:

- `ZA1`, `ZA2`, `ZR1` leaves the area `alarm=True` with zone 2.
- `ZR2` then clears the area.
- A single-zone alarm/restore behaves exactly as before.

#### D2. Zone-to-area mapping — P1 for two-area installs, P2 otherwise

Problem: a zone alarm marks both areas. With one area this is invisible; with
two areas it is a false alarm in the other area.

Implementation:

- Add `"area": 1` to each zone option in the config and options flow.
- Default to `1` for existing zones (read-time default, no config-entry version
  bump required).
- `handle_zone_state_change` maps the zone to its area.
- If the panel sends area information for a zone, prefer the panel’s value and
  fall back to the configured mapping.
- Document that users with two areas must map their zones in the options flow.

Acceptance criteria:

- Zone mapped to Area B alarms only Area B.
- A zone with no mapping defaults to Area A and does not alarm Area B.
- The options flow preserves an existing mapping when a zone is not edited.

#### D3. System Status sensor aggregates areas — P1

Problem: `CrowSystemSensor.native_value` reads `system_state` for `alarm`,
`armed`, `stay_armed`, `exit_delay`, and `stay_exit_delay`, but those keys live
in `area_state`. The sensor never reports alarm/armed.

Implementation:

- Compute the text from all areas:
  1. any area `alarm` → `ALARM`
  2. any area `armed` → `Armed Away`
  3. any area `stay_armed` → `Armed Stay`
  4. any area `exit_delay` → `Exit Delay`
  5. any area `stay_exit_delay` → `Stay Exit Delay`
  6. mains fail → `Power Failure`
  7. battery fail → `Low Battery`
  8. otherwise `Ready`
- Add a test that arms an area and raises a zone alarm and checks the text.

#### D4. Alarm panel attributes — P2

- Expose `alarm_zones` (list) in the alarm panel attributes.
- Keep `alarm_zone` for backward compatibility.

#### D5. Tests — P1

- Single-area, one zone alarm/restore.
- Single-area, two zones alarm, one restores.
- Two areas, zone mapped to each area.
- Area disarm clears the alarm set.
- System Status text for each state.

---

### EPIC E — protocol robustness

#### E1. Full-match parsing — P2

- Replace `re.match(pattern, raw)` with `re.fullmatch(pattern, raw)`.
- Precompile all patterns once at import.
- Verify that `ZBY`, `ZBYR`, `ZTA`, `ZTR`, `ZBF`, `ZBR` still match in the
  correct order.

#### E2. Bounded receive buffer — P2

- Cap the buffer at 64 KiB.
- On overflow, log a warning, clear the buffer, and drop the connection so the
  protocol resynchronises from a fresh status dump.

#### E3. Unknown-line logging — P2

- Log unknown lines at debug with a counter.
- Expose `unhandled_lines` in diagnostics.
- This is how we discover new messages from the 2017 firmware.

#### E4. Golden replay tests — P2, depends on a capture

- Add `tests/fixtures/panel_capture.log` from a real debug capture (codes
  redacted).
- Replay each line through `_dispatch_line` and assert the resulting state.
- Cover arm, disarm, exit delay, zone open/close, alarm/restore, tamper,
  bypass, mains fail/restore, battery fail/restore, output on/off.

The capture is not available yet; mark this issue as blocked until the user
provides one.

#### E5. Event memory — P3

- The protocol defines `MEME`/`MEMX` but the integration never uses them.
- Consider a diagnostic sensor or HA event for the panel’s 255-event memory.
- Do not include in the reliability release.

---

### EPIC F — Home Assistant 2026.12 and Marketplace

#### F1. `DeviceInfo` dataclass and `async_get_or_create_from_info` — P2

- `build_device_info` returns a real `DeviceInfo(...)`.
- Replace `**build_device_info(...)` in `async_get_or_create` with
  `async_get_or_create_from_info(config_entry_id=..., device_info=...)`.
- Replace `**zone_device_info(...)` in the zone alignment code.
- This removes the 2026.12 deprecation warning and the 2027.12 breakage.

#### F2. Child device for `Crow Alarm Sensors` — P2

- `CrowZoneSensor.device_info` returns `ChildDeviceInfo` with
  `identifiers={(DOMAIN, "crow_sensors")}`, `name="Crow Alarm Sensors"`, and
  `parent_device_id=runtime_data.device_id`.
- `_async_align_zone_entities` registers the device with
  `async_get_or_create_child_from_info` before entities are added.
- Remove `via_device_id`, `manufacturer`, `model`, and `sw_version` from the
  child info; they belong to the parent.
- The existing device ID is preserved because the identifiers match.
- Do not register `crow_sensors` as a main device during the same setup, or the
  registry will reject the conversion.

Acceptance criteria:

- The `crow_sensors` device becomes a child of `Crow Alarm System`.
- Its device ID and the entity IDs do not change.
- Device-targeted automations keep working.
- No `via_device_id` remains on the child.

#### F3. Config entry functions return `None` — P2

- `async_setup_entry` → `None`; raise `ConfigEntryError` for invalid data.
- `async_unload_entry` → `None`; use `async_unload_platforms_or_raise`.
- `async_migrate_entry` → `None`; raise `ConfigEntryError` instead of returning
  `False` for a downgrade.
- Update the stub harness expectations from `True` to `None`.

#### F4. Manifest and Marketplace metadata — P2

- `manifest.json`: add
  `"categories": ["security_safety.alarm_systems"]` and
  `"connectivity": ["network"]`.
- `hacs.json`: set `"homeassistant": "2026.12.0"` for the 2.4.0 release.
- Keep `issue_tracker`, `documentation`, `version`, `iot_class`, and
  `integration_type`.
- Add the Marketplace install badge and a `config_flow_start` My link to the
  README (optional but recommended).

#### F5. Entity translations — P2

- Add an `entity` section to `strings.json` and all five translation files.
- Use `_attr_translation_key` for:
  - binary sensors: `mains`, `battery`, `tamper`, `line`, `dialler`,
    `zone_battery`
  - sensor: `system_status`, `last_alarm`
  - buttons: `toggle_chime`, `relay_1`, `relay_2`
- Keep user-provided zone/output/area names as they are.
- Extend `tests/verify_config_flow.py` to check entity translation parity.

#### F6. Remove the legacy `async_setup` hook — P3

- `async_setup` returns `True` but there is no `async_step_import`.
- Remove it, or implement a real import step. A config-flow-only integration
  does not need it.

#### F7. Real Home Assistant test harness — P2

- Add `pytest-homeassistant-custom-component` pinned to the release matching
  Home Assistant 2026.12.0.
- Add `pytest.ini`, `tests/conftest.py`, and tests for:
  - config flow and options flow
  - setup/unload and `runtime_data`
  - device registry: hub, child device, entity device IDs
  - entity states and availability
  - alarm state machine and translations
  - diagnostics redaction
- Keep the existing fast stub harnesses; run both in CI.

#### F8. hassfest and Marketplace manifest check — P2

- Add `home-assistant/actions/hassfest` to CI.
- Validate the repository against the Marketplace `hacs.json` schema in CI (no third-party action needed).
- Both are required for the Marketplace catalog.
- Fix any warnings they surface.

---

### EPIC G — multi-panel and registry hygiene

#### G1. Decide single-instance vs multi-panel — P1 decision

Current state: the config flow allows multiple entries (unique ID is
`host_port`), but all device identifiers and most unique IDs are global, so a
second entry collides.

Options:

- **Single instance (recommended short term):** abort the config flow when any
  entry already exists, with a clear translated reason. This matches the
  current architecture and prevents broken setups.
- **Multi-panel (long term):** prefix every unique ID and device identifier
  with `entry_id`, and migrate existing registry entries in place with
  `entity_registry.async_update_entity(new_unique_id=...)` and
  `device_registry.async_update_device(new_identifiers=...)` if supported.

Decision needed from the maintainer. For a single-panel installation this does
not change behaviour.

#### G2. Scope unique IDs and identifiers — P2 (multi-panel only)

- `crow_zone_N` → `{entry_id}_crow_zone_N`
- `crow_sys_key` → `{entry_id}_crow_sys_key`
- `crow_output_N` → `{entry_id}_crow_output_N`
- `crow_toggle_chime` → `{entry_id}_crow_toggle_chime`
- `crow_relay_N` → `{entry_id}_crow_relay_N`
- `crow_system_status_text` → `{entry_id}_crow_system_status_text`
- `crow_alarm_zone_area_N` → `{entry_id}_crow_alarm_zone_area_N`
- `crow_alarm_panel` → `{entry_id}_crow_alarm_panel`
- `crow_sensors` → `{entry_id}_crow_sensors`
- Migrate in `async_migrate_entry` or a setup-time registry migration.

#### G3. Tests — P2

- Two entries can be created and do not collide.
- Existing single-entry registry IDs survive the migration.

---

### EPIC H — asyncio transport (`3.0.0`)

#### H1. Transport abstraction — P2

- Define a small transport interface: connect, read lines, write command,
  close.
- Keep the parser and state model independent of the transport.

#### H2. Asyncio supervisor — P2

- `asyncio.open_connection` with `asyncio.wait_for`.
- Read loop with a buffer and line parser.
- Keep-alive task and watchdog.
- Reconnect with jittered backoff and cancellation on unload.

#### H3. Command writer — P2

- `await writer.drain()` with a timeout.
- Serialize commands and enforce the 250 ms minimum spacing.
- Return `bool` or raise a typed error.

#### H4. Remove thread/executor hops — P2

- `CrowIPAlarmPanel` becomes asyncio-native.
- Entities `await` controller methods.
- Remove `call_soon_threadsafe` and the worker thread.

#### H5. Replay and benchmark — P2

- Reuse the Phase 1 replay fixtures.
- Measure startup, reload, reconnect, and command latency.
- Add a benchmark script or test that fails if reload exceeds the SLO.

#### H6. Rollout and rollback — P2

- Ship as `3.0.0` behind no feature flag; keep `2.4.x` as the stable fallback.
- The public entity/device model must not change.
- If the asyncio transport regresses, users can reinstall `2.4.x`.

---

## 6. Test matrix

| Area | Test | Phase |
| --- | --- | --- |
| Protocol | command wire formats, parsing, change-only dispatch | existing |
| Connection | blip absorption, backoff growth, watchdog, half-open peer | 2.3.0 |
| Connection | thread join, no overlapping sockets, fast reload | 2.3.0 |
| Commands | failed send raises, no optimistic state, code redaction | 2.3.0 |
| Alarm | single-zone alarm/restore, multi-zone, two-area mapping | 2.3.0 |
| Sensors | System Status text for alarm/armed/mains/battery | 2.3.0 |
| Protocol | fullmatch, buffer cap, unknown lines | 2.3.0 |
| Config | setup/unload, migration, options flow | existing + 2.4.0 |
| Registry | hub device, child device, entity device IDs, ID preservation | 2.4.0 |
| HA API | real HA 2026.12 pytest run, no deprecation warnings | 2.4.0 |
| Translations | entity names in all five languages | 2.4.0 |
| Marketplace | hassfest + Marketplace manifest check | 2.4.0 |
| Transport | asyncio connect/read/reconnect/cancel, benchmarks | 3.0.0 |

---

## 7. Migration and compatibility notes

### 7.1 Config entry

- `CONFIG_ENTRY_VERSION` stays `2` for the reliability release.
- Zone-to-area mapping is read with a default (`area=1`), so no version bump is
  required.
- If unique IDs are scoped, add a registry migration, not necessarily a config
  entry version bump.

### 7.2 Device registry

- The hub device `Crow Alarm System` stays a main device.
- `Crow Alarm Sensors` becomes a child device with the same identifiers and
  device ID.
- No entity IDs change.
- The retired per-type zone devices are still removed when empty.

### 7.3 Entity registry

- No entity ID rewrites.
- If unique IDs are scoped, update them in place and keep the entity IDs.

### 7.4 Home Assistant versions

- `2.3.x`: keep `hacs.json` at `2026.10.1` so users on 2026.10/11 can install
  the reliability release.
- `2.4.x`: bump to `2026.12.0` when using the 2026.12-only APIs
  (`async_get_or_create_from_info`, `async_unload_platforms_or_raise`).
- `3.0.x`: same minimum as `2.4.x`.

---

## 8. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Watchdog drops a healthy but quiet panel | Only trigger after a `STATUS` probe has been sent and no bytes arrive; use a generous probe timeout. |
| Child device conversion rejected | Register `crow_sensors` only as a child on the first setup after the update; do not register it as a main device in the same setup. |
| Registry unique ID migration breaks entity IDs | Update unique IDs in place and assert entity IDs are unchanged in tests. |
| Asyncio rewrite changes protocol timing | Keep the parser and state model, replay the same fixtures, and ship as a major version. |
| Panel firmware cannot handle the 250 ms command gap | Make the gap a module constant; test arm/disarm on the real panel; adjust if needed. |
| Two-area mapping default changes behaviour | Default to Area A, document it, and ask users with two areas to confirm the mapping. |
| Marketplace users on older HA cannot install 2.4.0 | Publish 2.3.x first; set the minimum version only in 2.4.0. |

---

## 9. Open questions

1. **Single instance or multi-panel?** The current registry identifiers are
   global. Recommend enforcing a single instance short term, then scoping IDs
   for multi-panel support.
2. **Keep-alive**: keep 30 s (the panel’s own driver value) or allow 15 s for
   faster detection? Recommend 30 s with a 10–15 s probe timeout.
3. **Command gap**: is 250 ms enough for the 2017 firmware? Test on the real
   panel.
4. **Debug capture**: provide a `custom_components.crowipmodule: debug` log with
   arm/disarm/zone events (codes redacted) so the replay tests can cover the
   real firmware.
5. **Per-zone alarm/tamper/bypass entities**: currently attributes. Do you want
   separate diagnostic binary sensors?
6. **Event memory**: should the panel’s 255-event memory be exposed?
7. **Two areas**: do you use Area B? If not, the zone-to-area mapping can stay
   a simple default.

---

## 10. Definition of done

A release is done when:

- All existing harnesses pass.
- New tests for the changed behaviour pass.
- `hassfest` and the Marketplace manifest check pass.
- `manifest.version` equals the release tag.
- The release notes state the minimum Home Assistant version.
- The README and `info.md` describe the new behaviour.
- No user code appears in logs.
- A real Home Assistant 2026.12 instance starts, connects, arms, disarms, and
  reloads without deprecation warnings.

---

## 11. Implementation status

### Shipped in `2.2.1` (2026-12-07)

| ID | Status |
| --- | --- |
| A1 | **Done.** The fixed `2.2.0` code (`416d5b6`) re-released under a version the Marketplace will offer. Commit `0927d4f`, tag `2.2.1`. |

### Shipped in `2.4.0` (2026-12-07)

| ID | Status | Where |
| --- | --- | --- |
| A2 | **Done.** Tag/version guard in CI. | `tests/verify_release_tag.py`, `.github/workflows/verify.yml` |
| A3 | **Done.** Release checklist. | `docs/RELEASING.md` |
| B1 | **Done.** Watchdog after every `STATUS` probe, 10–30 s deadline. | `crow_base_client.py::_listen_loop` |
| B2 | **Done.** `SO_KEEPALIVE` + 30/10/3 where supported. | `crow_base_client.py::_connect` |
| B3 | **Done.** Two immediate retries, then jittered 2–30 s backoff, reset after 60 s. | `crow_base_client.py::_run_loop` |
| B4 | **Done.** Thread join (5 s), no sleeps in setup, connect aborted on stop. | `crow_base_client.py::stop`, `__init__.py` |
| B5 | **Done.** `transport` block in diagnostics. | `crow_base_client.py::diagnostics`, `diagnostics.py` |
| B6 | **Done.** Repair issue after 5 consecutive failed connects. | `__init__.py` |
| B7 | **Done.** First failure warns, retries log at debug. | `crow_base_client.py::_connect` |
| C1 | **Done.** Command methods return `bool`. | `alarm_panel.py`, `crow_base_client.py` |
| C2 | **Done.** Translated `HomeAssistantError` at every entity. | `alarm_control_panel.py`, `switch.py`, `button.py` |
| C3 | **Done.** No optimistic output state. | `switch.py` |
| C4 | **Done.** 250 ms minimum command gap. | `crow_base_client.py::send_data` |
| C5 | **Done.** `KEYS ****E` in every log line. | `crow_base_client.py::_redact_command` |
| C6 | Deferred — needs the asyncio writer (H3). | — |
| D1 | **Done.** Per-area `alarm_zones` set. | `crow_base_client.py::handle_zone_state_change` |
| D2 | **Done.** Zone→area selector, default Area A. | `config_flow.py`, `alarm_panel.py::zone_areas` |
| D3 | **Done.** System Status aggregates both areas and the system flags. | `sensor.py::CrowSystemSensor` |
| D4 | **Done.** `alarm_zones` attribute, JSON-safe. | `alarm_control_panel.py` |
| D5 | **Done.** Multi-zone and mapping tests. | `test_crow_protocol.py` |
| E1 | **Done.** `fullmatch` over precompiled patterns. | `crow_base_client.py::_parse_line` |
| E2 | **Done.** 64 KiB cap drops the link. | `crow_base_client.py::_listen_loop` |
| E3 | **Done.** Unknown lines counted, `transport.unhandled_lines`. | `crow_base_client.py` |
| E4 | Deferred — needs a capture from the real panel. | — |
| E5 | Deferred (P3). | — |
| F1 | **Done.** `DeviceInfo` dataclass, `async_get_or_create_from_info`. | `device.py`, `__init__.py` |
| F2 | **Done.** `ChildDeviceInfo`, `async_get_or_create_child_from_info`, existing device converted in place. | `device.py::build_zone_device_info`, `__init__.py` |
| F3 | **Done.** Setup/unload/migration return `None`, raise `ConfigEntryError`. | `__init__.py` |
| F4 | **Done.** `categories`, `connectivity`, version, `hacs.json` floor. | `manifest.json`, `hacs.json` |
| F5 | **Done.** Entity translation keys in five languages. | `strings.json`, `translations/*.json` |
| F6 | **Done.** Legacy `async_setup` removed. | `__init__.py` |
| F7 | **Blocked.** No `pytest-homeassistant-custom-component` release pins HA 2026.12 yet. Substituted by a real-HA-API contract harness. | `tests/verify_ha_2026_contract.py` |
| F8 | **Done.** hassfest job plus the Marketplace manifest check. | `.github/workflows/verify.yml` |
| G1 | **Decision taken: single instance.** Config flow aborts with `single_instance_allowed`. | `config_flow.py` |
| G2 | Deferred — needs the ID migration, not safe without G3. | — |
| G3 | Deferred with G2. | — |

### Not started (`3.0.0`)

H1–H6 (asyncio transport, command writer, removal of the thread and executor hops, benchmarks,
rollout) remain the long-term track. They are additive: nothing in `2.4.0` blocks them, and the
protocol parser, state model and entity contracts stay as they are.
