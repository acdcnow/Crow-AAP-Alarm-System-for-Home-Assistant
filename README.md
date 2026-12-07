<p align="center">
  <img src="custom_components/crowipmodule/brand/logo.png" alt="Crow/AAP Alarm IP Module" width="420">
</p>

# Crow/AAP Alarm IP Module

A local TCP integration for **Home Assistant 2026.12** that brings a **Crow Runner 8/16** (or an
AAP / Arrowhead **ESL-2** board) into Home Assistant. The panel's IP Module streams its ASCII event
lines over a socket on port 5002; the integration turns them into one alarm control panel per area,
one binary sensor per zone, switches for the board outputs, and buttons for the keypad functions.

No cloud, no YAML, no external Python package: the protocol driver is vendored inside
`custom_components/crowipmodule/pycrowipmodule/` and ships with the integration.

* Current release: **2.4.3**
* Requires **Home Assistant 2026.12.0** or newer (Python 3.14.2+)
* Developed against panel firmware `Ver 2.10.3628 2017 Oct 20 09:48:43`

## Version matrix

| Home Assistant | Use this version | Note |
| --- | --- | --- |
| 2026.12 and newer | **2.4.3** | current release |
| 2026.10 - 2026.11 | **2.2.1** | same driver fixes, without the 2026.12 requirement |
| 2026.9 | **2.1.4** | last release for the older device registry API |

Do not run `2.2.0`. That tag was moved after release without a version bump, so the Marketplace can
still hand out a build with the connection bugs. `2.2.1` and every release from `2.4.3` on contain the
fix.

Do not run `2.4.0`, `2.4.1` or `2.4.2` either: they build the zone device with the wrong
`ChildDeviceInfo` signature, so **no zone binary sensor is created** on Home Assistant 2026.12. `2.4.3`
is that code with the fix.

## Requirements

| Item | Value |
| --- | --- |
| Home Assistant | `2026.12.0` or newer, Python `3.14.2+` |
| Panel | Crow Runner 8/16, AAP ESL-2, or a compatible board with an IP Module |
| IP Module | R4816-IP, R4816-4G-IP or APP POD, **ASCII protocol enabled**, static LAN IP |
| Network | TCP `5002` reachable from Home Assistant, no other client connected |
| Panel model limits | 2 areas, 16 zones, 8 wired outputs |

## Entities

Entities are created from the options you enter in the wizard, so the counts follow your panel.

| Domain | Count | What it does |
| --- | --- | --- |
| `alarm_control_panel` | 1 per area (1-2) | Arm away, arm home (stay), disarm, trigger (panic). Numeric keypad in the UI. |
| `binary_sensor` (zones) | up to 16 | Open / closed / alarm / tamper. Attributes: `open`, `bypass`, `alarm`, `tamper`. The zone type sets the device class: window, motion, door, smoke, gas, carbon monoxide, tamper, safety. |
| `binary_sensor` (system) | 6 | Mains Power, System Battery, System Tamper, Phone Line, Dialler, Zone Battery. Diagnostic category. |
| `switch` | 0-8 | One per named board output. Momentary: `on` sends the toggle command. |
| `button` | 3 | Toggle Chime, Relay 1, Relay 2. |
| `sensor` | 1 + 1 per area | **System Status** (`Ready`, `Armed Away`, `Armed Stay`, `Exit Delay`, `Stay Exit Delay`, `Power Failure`, `Low Battery`, `ALARM`) and **"&lt;Area&gt; Last Alarm"**. Both diagnostic. |

Every connection-backed entity becomes **unavailable** while the TCP link is down, so nothing shows
stale state.

The alarm panel entity exposes the raw area flags as attributes: `alarm`, `armed`, `stay_armed`,
`disarmed`, `exit_delay`, `stay_exit_delay`, `alarm_zone` and `alarm_zones` (sorted list of every
zone currently in alarm in that area).

### Devices

| Device | Model | Contents |
| --- | --- | --- |
| **Crow Alarm System** | IP Module | Alarm panels, switches, buttons, system sensors. Reports the firmware version, the configured host and a link to `http://<host>`. |
| **Crow Alarm Sensors** | IP Module Zone | All zone binary sensors. Registered as a **child device** of the panel (`parent_device_id`), which Home Assistant 2026.12 requires instead of `via_device_id`. |

The zone type decides the sensor's device class and icon, not the device it is registered on, so
re-typing a zone later never leaves its entity on the wrong device.

## Connection behaviour

This is the part that decides whether the integration *feels* reliable.

* **Keep-alive probe.** Every `keepalive_interval` seconds (default **30**, allowed 15-3600) a
  `STATUS` line is sent. It refreshes the state and doubles as a watchdog.
* **Half-open detection.** If the probe gets **no answer at all** within the probe timeout
  (keep-alive / 2, clamped to 10-30 s, so 15 s at the default), the socket is closed and the link
  reconnects. An idle socket can no longer report *connected* forever while the panel is dead.
* **TCP keep-alive** is enabled on the socket (30 s idle, 10 s interval, 3 probes).
* **Immediate retries.** A link that had been up for at least 5 s is retried straight away, up to
  twice in a row, so a short blip never reaches Home Assistant at all.
* **Jittered backoff.** Once the retries are used up, the reconnect delay is drawn at random below a
  ceiling that doubles from 2 s to 30 s, so a rebooting panel is not hammered by several clients at
  once.
* **Command pacing.** Commands are separated by at least 250 ms so the panel's line parser keeps up.
* **No silent failures.** A command that cannot be sent raises a translated error
  (`command_failed`, or `code_required` when no code is available), and the switch state always
  follows what the panel echoed - never an optimistic guess.
* **Repair issue.** After 5 consecutive failed connects Home Assistant raises a *Crow IP Module
  unreachable* repair issue; it is removed again as soon as a connect succeeds.
* **Redacted logs.** User codes are masked in every log line (`KEYS ****E`).
* **Cheap state updates.** A probe that reports no change does not reach any entity, so the recorder
  and the frontend are not rewritten every cycle.
* **Diagnostics counters.** `reconnect_count`, `failed_connect_count`,
  `consecutive_failed_connects`, `seconds_since_last_rx`, `seconds_connected`, `probe_timeout` and
  the unhandled-line counter are exposed in the diagnostics download.

## Installation

### Marketplace

The integration is not in the Marketplace catalogue yet, so it is added as a **custom repository**.

1. Open the **Marketplace** in the Home Assistant sidebar (Home Assistant 2026.12+).
2. Connect GitHub when asked - the Marketplace needs the connection for custom repositories.
3. Open the top-right menu and select **Custom repositories**.
4. Repository: `https://github.com/acdcnow/Crow-AAP-Alarm-System-for-Home-Assistant`
5. Category: **Integration**. Click **Add**.
6. Install **Crow/AAP Alarm IP Module** from the list and restart Home Assistant.

### Manual

1. Copy the `crowipmodule` folder from this repository into `/config/custom_components/` so that
   `/config/custom_components/crowipmodule/manifest.json` exists.
2. Restart Home Assistant.

## Configuration

Everything is set up in the UI. Go to **Settings > Devices & Services > + Add Integration >
Crow/AAP Alarm IP Module**.

| Step | Fields |
| --- | --- |
| 1. Connection | Host, port (default `5002`), keep-alive (default `30` s), timeout (default `10` s), firmware profile (`Ver 2.10.3628 2017`, or `unsupported` for untested builds), arm sequence, number of areas / zones / outputs |
| 2. Areas | Area 1 and Area 2 name, plus an optional code per area |
| 3. Outputs | A name per output, blank to skip it |
| 4. Zones | A name, a type and an **area (Area A / Area B)** per zone |

Leave the code fields empty if you want Home Assistant to prompt for the code on the keypad; a
stored code is sent automatically and the keypad becomes optional.

**Options.** The same screens are available under **Settings > Devices & Services > Crow/AAP Alarm
IP Module > Configure**. Changing the zone, output or area count re-runs the matching step; existing
entries keep their names and values.

**Upgrades.** The keep-alive value `300` that older entries carried is migrated to `30` on first
start, because 300 s was long enough for the module to close the idle socket - which is exactly the
reconnect flapping this release fixes.

### Arm sequence

The Crow protocol has no single "arm with code" command: either the bare `ARM` / `STAY` completes the
arming, or the panel then waits for the user code followed by Enter.

| Option | Arm Away sends | Arm Home sends | Use when |
| --- | --- | --- | --- |
| **Command, then code + Enter** (default) | `ARM `, then `KEYS <code>E` | `STAY `, then `KEYS <code>E` | the panel waits for the code (matches 2.0.0) |
| **Command only** | `ARM ` | `STAY ` | the panel arms on the command and the following code press would disarm it |

`E` is the Enter key, so `KEYS <code>E` is the keypad equivalent of typing the code and pressing
Enter. Disarming is always `KEYS <code>E` followed by `STATUS `, whatever is selected here.

If **Command, then code + Enter** is selected and the area has no stored code, only the arm command
is sent and a warning is logged.

## Usage

### Alarm panel

* **Arm Away / Arm Home** - sends the configured sequence for that area.
* **Disarm** - sends the code followed by Enter.
* **Trigger** - sends `PANIC`.

Use a standard Alarm Panel card, or the dashboard in [`dashboards/`](dashboards/README.md).

### Outputs and buttons

* **Switches** toggle the board outputs (`OO<n>`). The panel treats those as momentary, so two
  toggles within one status refresh are debounced to avoid a double trigger. The state shown is the
  one the panel reported.
* **Toggle Chime** switches the keypad chime; **Relay 1** / **Relay 2** briefly energise the board
  relays (`RL1` / `RL2`).

### Bypass

Bypassing is **not** available from Home Assistant. Each zone entity exposes the panel's bypass flag
(fed by the `ZBY` / `ZBYR` messages), but there is no service, button or alarm mode that sets it -
bypass from the keypad.

## Dashboard

A ready-to-use Lovelace dashboard ships in [`dashboards/`](dashboards/README.md). It needs no
packages, no template sensors and no custom cards - only an `input_boolean.expert_mode` helper.

| Standard view | Expert view |
| --- | --- |
| ![Standard view](dashboards/preview/screenshot-standard.jpg) | ![Expert view](dashboards/preview/screenshot-expert.jpg) |

The standard view shows arming, the state of the house, doors, windows and motion plus conditional
banners for alarm, panel fault and exit delay. The expert view adds the panel diagnostics, the
classic keypad card with a guarded panic trigger, a 72 h event log and a 24 h zone history.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Connection refused | another client holds the single allowed TCP connection (older module firmware allows one only) | close the app or ULD session that is connected; the integration retries with backoff |
| Entities unavailable after a reboot | the module is still coming up | wait for the backoff; the link reconnects on its own within 30 s |
| Arming does nothing | the panel waits for the code | store an area code or select **Arm Sequence: Command, then code + Enter** |
| The panel disarms instead of arming | the panel arms on the bare command, the code press is read as disarm | select **Arm Sequence: Command only** |
| Status stays unknown after start | the panel was busy when the first `STATUS` was sent | wait one keep-alive cycle, or reload the integration |
| Repair issue "Crow IP Module unreachable" | 5 consecutive failed connects | check power and network of the module; the issue clears on the next successful connect |
| Zones report nothing | the module is not sending ASCII lines | enable the ASCII protocol in the IP module web interface |

### Debug logging

```yaml
logger:
  default: info
  logs:
    custom_components.crowipmodule: debug
```

The log shows the raw conversation with the panel, with user codes masked. For a deeper look, use
the **Diagnostics** download described below.

## Diagnostics

**Settings > Devices & Services > Crow/AAP Alarm IP Module > Download diagnostics** returns the
entry data (host and codes redacted), the options, the connection counters, the full internal state
(system, areas, zones, outputs) and a per-zone registry report showing which device and entity id
each zone ended up on. The last part is what to attach to a bug report about entities appearing on
the wrong device.

## Translations

Entity names, the wizard, error messages and the repair issue are translated into English, German,
Spanish, French and Italian.

## Documentation

| Document | Contents |
| --- | --- |
| [Architecture Concept Document](docs/ACD.md) | context, architectural decisions, runtime view, quality attributes, risks |
| [Software Design Document](docs/SDD.md) | modules, signatures, data models, protocol tables, per-entity contracts |
| [Workflows and Diagrams](docs/WORKFLOWS.md) | Mermaid diagrams: setup, data flow, commands, connection lifecycle, release |
| [Reliability Plan](docs/RELIABILITY_PLAN.md) | the issue catalogue behind 2.4.x and its implementation status |
| [Releasing](docs/RELEASING.md) | tag, version and validation checklist |
| [Dashboard](dashboards/README.md) | Lovelace dashboard with an offline preview |

Older notes are in the [wiki](https://github.com/acdcnow/Crow-AAP-Alarm-System-for-Home-Assistant/wiki).

## Credits

The protocol driver is derived from the `pycrowipmodule` library by @febalci (MIT), vendored into
`custom_components/crowipmodule/pycrowipmodule/` so that the integration has no external
dependency. Original custom component and PyPI author: @febalci.

<details>
<summary><strong>Previous version of this README (snapshot, kept for reference)</strong></summary>

# Crow/AAP Alarm IP Module for Home Assistant

This is a custom integration for **Home Assistant** to control **Crow Runner**, **AAP (Arrowhead Alarm Products)**, and compatible alarm systems equipped with the **IP Module** (ESIM/TCP) running Firmware Ver 2.10.3628 2017 Oct 20 09:48:43.

Unlike previous solutions, this integration uses a **direct local TCP implementation** (the driver is vendored inside the integration, so no external Python dependency is installed) to ensure robust connection handling, specific command sequences (`Code` -> `Command` -> `Enter`), and accurate status parsing.

> **Current release: `2.4.2`.** Targets Home Assistant 2026.12.0.
> Users still on Home Assistant 2026.9 should stay on `2.1.4`; installs on
> 2026.10 or 2026.11 should move to **`2.2.1`**, which carries the same
> connection fixes as `2.4.2` without the 2026.12 requirement.
>
> `2.4.1` and `2.4.2` add no behaviour: `2.4.1` fixed the `manifest.json` key order
> hassfest requires, `2.4.2` is a documentation and CI cleanup.
>
> `2.4.0` is the reliability release. It fixes the two things that made the
> integration feel unreliable: a link that looked alive while the panel had
> stopped answering, and commands that failed without telling anyone.
>
> * a keep-alive `STATUS` that gets **no answer at all** now closes the socket and
>   reconnects - a half-open link can no longer report *connected* forever;
> * TCP keep-alive is enabled on the socket, and reconnects use a **jittered
>   backoff** (2 s to 30 s) instead of hammering a panel that is rebooting;
> * a failed command raises a translated error instead of silently doing nothing,
>   and an output switch reports what the panel echoed, never an optimistic guess;
> * **multiple zones in alarm** are tracked per area, so restoring one zone no
>   longer makes the panel report *disarmed* while another zone is still in alarm;
> * a zone can be mapped to **Area A or Area B** (unmapped zones stay on Area A);
> * the **System Status** sensor reports *Alarm* during an alarm instead of sitting
>   on *Ready*;
> * user codes are **redacted** in every log line (`KEYS ****E`);
> * entity names are **translated**, the zone device is a real child device of the
>   panel, and a **repair issue** is raised when the panel stays unreachable.
>
> ⚠️ **If you are on `2.2.0` you may be running the broken build.** The `2.2.0` tag
> was moved after release without a version bump, so the Marketplace never offered
> the fix. `2.2.1` is that fixed build under a version the Marketplace will offer,
> and `2.4.1` adds the reliability work on top. See
> [Version history correction](CHANGELOG.md#240---2026-12-07).
>
> The `2.1.0-beta.*`, `2.2.0-beta.1` and `2.2.0b1` pre-releases are superseded.

## ✅ Requirements

* **Home Assistant 2026.12.0 or newer** (Python 3.14.2+).
* A Crow Runner 8/16 or AAP ESL-2 board with the IP Module / APP POD.
* The panel must speak the ASCII line protocol on TCP port `5002` (the default).

## 📚 Documentation

**Design documents (in this repository)**

| Document | What it covers |
|---|---|
| [Architecture Concept Document](docs/ACD.md) | Context, architectural decisions, runtime view, quality attributes, risks |
| [Software Design Document](docs/SDD.md) | Modules, signatures, data models, protocol tables, per-entity contracts |
| [Workflows and Diagrams](docs/WORKFLOWS.md) | Mermaid diagrams: setup, data flow, commands, connection lifecycle, release |
| [Dashboard](dashboards/README.md) | Ready-to-use Lovelace dashboard (standard + expert view) with an offline preview |

**Wiki**

| Page | Audience |
|---|---|
| [Home / landing page](https://github.com/acdcnow/Crow-AAP-Alarm-System-for-Home-Assistant/wiki) | Everyone - picks the right track for your version |
| [HA 2026.09 Development Branch](https://github.com/acdcnow/Crow-AAP-Alarm-System-for-Home-Assistant/wiki/HA-2026.09-Development-Branch) | Users of the `2.1.0` release |
| [Archived Documentation](https://github.com/acdcnow/Crow-AAP-Alarm-System-for-Home-Assistant/wiki/Archived-Documentation) | Users still on 1.x / 2.0.0 |

**Interactive architecture map** - [GitDiagram](https://gitdiagram.com/acdcnow/crow-aap-alarm-system-for-home-assistant) renders the repository as a component graph. Note that it reads the **default branch** only (`master`).

## 🌟 Features

* **Alarm Control Panel:**
* Supports **Arm Away**, **Arm Home (Stay)**, **Disarm**, and **Trigger (Panic)**.
* **Keypad Support:** Forces a numeric keypad in the UI to input your user code.
  Set a *default code* on the entity if you want to arm and disarm without the prompt.
* **Correct Command Sequence:** Automatically handles the required protocol sequence (e.g., `Code` + `ARM` + `Enter`).
* Entities become **unavailable** when the TCP connection drops, instead of silently showing stale state.
  A brief network blip is absorbed first: the driver retries the link once before it reports
  anything, so a short interruption does not flip every entity twice.


* **Binary Sensors (Zones):**
* Supports up to 16 zones.
* Configurable device class (Motion, Door, Window, Smoke, etc.) via the UI.
* Real-time status updates (Open/Closed/Alarm/Tamper).
* Zones are grouped into a single sub-device (`Crow Alarm Sensors`) linked to the main panel. The
  zone **type** (door, window, motion, ...) sets the sensor's icon and device class, not the device it
  is registered on.


* **Switches (Outputs):**
* Control up to 8 board outputs.


* **Buttons:**
* **Toggle Chime**, plus **Relay 1** / **Relay 2** momentary activation.


* **System Status:**
* Monitors **Mains Power**, **Battery Health**, **Tamper**, **Phone Line**, **Dialler** and **Zone Battery**.
* Handles "Power Failure" and "Low Battery" alerts correctly (no false alarms on restart).


* **Device page:** the panel reports its firmware version, the configured host and links to `http://<host>`.
* **Diagnostics:** downloadable from the integration page with area codes and the host redacted.

---

## Dashboard

A ready-to-use Lovelace dashboard for this integration ships in
[`dashboards/`](dashboards/README.md). It needs **no packages, no template
sensors and no custom cards** - the only requirement is an
`input_boolean.expert_mode` helper.

| Standard view | Expert view |
| --- | --- |
| ![Standard view](dashboards/preview/screenshot-standard.jpg) | ![Expert view](dashboards/preview/screenshot-expert.jpg) |

* **Standard** (`expert_mode = off`) - arming with the compact `alarm-modes`
  tile, the state of the house, doors, windows and motion, plus conditional
  banners for alarm, panel fault and exit delay.
* **Expert** (`expert_mode = on`) - adds the panel diagnostics, the classic
  keypad card with a guarded panic trigger, a 72 h event log and a 24 h zone
  history.

Every summary is computed by the cards themselves, so there is nothing else to
install. See [dashboards/README.md](dashboards/README.md) for the install steps,
the entity ids and the offline preview.

![Alarm state](dashboards/preview/screenshot-alarm.jpg)



---

## 📥 Installation

### Option 1: Marketplace (Recommended)

This integration is not in the Marketplace catalog yet, so you add it as a **custom repository**.

1. Open the **Marketplace** in your Home Assistant sidebar (Home Assistant 2026.12+).
2. Connect GitHub when the Marketplace asks for it - it needs the connection to add custom repositories.
3. Open the menu in the top-right corner and select **Custom repositories**.
4. In the **Repository** field, paste the URL of this GitHub repository:
```text
https://github.com/acdcnow/Crow-AAP-Alarm-System-for-Home-Assistant

```
5. In the **Category** dropdown, select **Integration**.
6. Click **Add**.
7. Find **Crow/AAP Alarm IP Module** in the list and install it.
8. **Restart Home Assistant**.

### Option 2: Manual Installation

1. Download the `crowipmodule` folder from this repository.
2. Copy the `crowipmodule` folder into your Home Assistant's `custom_components` directory.
* Path: `/config/custom_components/crowipmodule/`


3. **Restart Home Assistant**.

---

## ⚙️ Configuration

This integration uses the Home Assistant **Config Flow** (UI). No YAML configuration is required.

1. Go to **Settings** > **Devices & Services**.
2. Click **+ Add Integration**.
3. Search for **Crow/AAP Alarm IP Module**.
4. Follow the setup wizard steps:

### Step 1: Area Configuration

* **Area 1 / Area 2 Name:** Give your partitions a name (e.g., "House", "Garage").
* **Default Code:** (Optional) If you enter a code here, it will be used as a fallback. However, it is recommended to leave this blank and enter your code via the Lovelace UI Keypad for security.

### Step 2: Relay Configuration

* **Relay 1 / Relay 2 Name:** Name your switchable outputs (e.g., "Garage Door", "Gate"). Leave blank if not used.

### Step 3: Zone Count

* **How many zones do you have?** Enter the total number (1-16).

### Step 4: Zone Details

* The wizard will generate fields based on the count you entered.
* **Name:** e.g., "Kitchen Window".
* **Type:** Select the device class (Motion, Door, Window, Smoke, etc.). It also decides the
  sub-device the zone is grouped into.

### Step 5: Connection

* **IP Address:** The local IP of your Alarm IP Module.
* **Port:** Usually `5002`.
* **Keep Alive:** Default `60` seconds.
* **Timeout:** Default `10` seconds.
* **Arm Sequence:** How the panel expects to be armed. Leave the default unless arming does
  nothing - see [Arming Sequence](#arming-sequence).

---

## 🎮 Usage

### Alarm Panel Card

Add the standard **Alarm Panel** card to your dashboard.

* **To Arm:** Press **Arm Away** or **Arm Home**. If no code is stored for the area, Home
  Assistant asks for one first; otherwise the stored code is sent automatically.
* **To Disarm:** Press **Disarm** and enter your user code (again, unless a code is stored
  for the area).
* **To Trigger:** Press **Trigger** to raise a panic alarm (`PANIC`).

### Bypassing a zone

Bypassing is **not available from Home Assistant**. The panel reports the bypass
state of every zone (the `bypass` attribute of each zone entity, fed by the
panel's `ZBY` / `ZBYR` messages), but this integration exposes no service, no
button and no alarm mode that sets it - bypass from the panel keypad.


### Arming Sequence

The Crow protocol has no single "arm with code" command. Depending on the firmware and how
the panel is programmed, either

* the bare `ARM` / `STAY` command completes the arming, or
* the panel sends `ARM` / `STAY` and then **waits for the user code followed by Enter**.

Select the matching behaviour with the **Arm Sequence** option, under
**Settings > Devices & Services > Crow/AAP Alarm IP Module > Configure** (it is also the last
step of the setup wizard).

| Option | Arm Away sends | Arm Home sends | Use when |
| --- | --- | --- | --- |
| **Command, then code + Enter** (default) | `ARM ` then `KEYS <code>E` | `STAY ` then `KEYS <code>E` | The panel waits for your code before it arms. This matches the behaviour of `2.0.0`. |
| **Command only** | `ARM ` | `STAY ` | The panel arms immediately on the command, and a following code press would cancel the arming. |

The trailing `E` in `KEYS <code>E` is the **Enter** key, so the sequence above is the keypad
equivalent of typing your code and pressing Enter. No separate Enter button is required.

**Disarming** is always keypad style - the code followed by Enter (`KEYS <code>E`, then
`STATUS `) - regardless of the selected arm sequence.

> [!NOTE]
> If **Command, then code + Enter** is selected but the area has no code stored, only the arm
> command is sent and a warning is written to the log. Store the area code, or switch to
> **Command only**.

### Switches

Entities will be created for `switch.relay_1` and `switch.relay_2` (if named). These can be used to toggle the PGM outputs on the board (e.g., to open a garage door).

Outputs are **momentary** on the Crow protocol: turning a switch on sends the `OO<n>` command, so the board toggles its output. Two consecutive toggles within one status refresh are debounced to avoid double-triggering.

### Buttons

* **Toggle Chime** - toggles the panel's keypad chime.
* **Relay 1** / **Relay 2** - briefly energise the board relays (`RL1` / `RL2`).

---

## 🛠️ Troubleshooting & Debugging

If you experience connection issues or incorrect status updates, please enable debug logging. This will show the raw communication between Home Assistant and the Alarm Panel.

Add the following to your `configuration.yaml`:

```yaml
logger:
  default: info
  logs:
    custom_components.crowipmodule: debug

```

**Common Issues:**

* **"Connection Refused":** Ensure no other device (or previous instance of Home Assistant) is connected to the IP Module. Older firmware only tolerated **one** active TCP connection at a time; newer firmware allows reconnects while an old socket is still winding down, and the integration retries with exponential backoff.
* **Status not updating:** Ensure your IP Module is configured to send ASCII messages.
* **"Unknown" state on boot:** The integration actively queries the status on connection. If the panel is busy, it might take a few seconds to sync.
* **Arming does nothing:** The panel is waiting for your user code. Set **Arm Sequence** to
  **Command, then code + Enter** and make sure the area has a code stored - see
  [Arming Sequence](#arming-sequence).
* **The panel disarms instead of arming:** Set **Arm Sequence** to **Command only**. On these
  panels the code press that follows the arm command is read as a disarm.

---

## 🌐 Supported Languages

The configuration flow is fully translated into:

* 🇬🇧 English
* 🇩🇪 German
* 🇪🇸 Spanish
* 🇮🇹 Italian
* 🇫🇷 French

---

## Credits

Based on the `pycrowipmodule` library by @febalci, which the driver inside
`custom_components/crowipmodule/pycrowipmodule/` is derived from (MIT).
Original custom component and pypi author: @febalci.
Refactored for Home Assistant 2026.9+ with Config Flow support, `entry.runtime_data`
and a `brand/` asset directory.

</details>
