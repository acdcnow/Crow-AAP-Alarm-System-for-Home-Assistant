"""Crow/AAP Alarm IP Module TCP client.

Threaded, blocking-socket transport (safe to run in a Home Assistant executor
thread) that speaks the Crow/AAP line protocol. Command wire-formats and the
RX line parser mirror the reference pycrowipmodule library, driven by the
COMMANDS and RESPONSE_FORMATS tables in crow_defs.py.

Two behaviours here exist purely to keep Home Assistant quiet:

* a state line that reports a value the panel already has is not dispatched at
  all, so the full status dump a ``STATUS`` probe provokes does not rewrite every
  entity, and
* the connection state is announced only when it really changes, and a blip that
  heals within one reconnect is not announced at all.
"""
import logging
import random
import re
import socket
import threading
import time

from .crow_defs import COMMANDS, RESPONSE_FORMATS

_LOGGER = logging.getLogger(__name__)

# Socket read timeout during the listen loop. Kept short (independent of the
# connection timeout) so the loop wakes regularly to service keep-alive and to
# notice a requested shutdown promptly.
_RECV_TIMEOUT = 5.0

# How long a link has to have held before a drop is treated as a network blip
# that is worth an immediate retry. A link that flaps faster than this is a real
# failure and goes through the backoff instead, which is what stops a panel that
# accepts and immediately drops from being hammered.
_STABLE_CONNECTION = 5.0

# After this much uptime the immediate-retry budget is reset: a long healthy
# link earns a fresh blip allowance.
_STABLE_RESET = 60.0

# At most this many immediate retries in a row; a link that keeps dropping after
# a few seconds then goes through the backoff.
_MAX_IMMEDIATE_RETRIES = 2

# Exponential backoff for real outages (seconds), with full jitter.
_RECONNECT_BASE = 2.0
_RECONNECT_MAX = 30.0

# Whatever the config entry carries, the keep-alive is clamped into this range.
# Below the lower bound the driver would probe on every read timeout, above the
# upper bound it would not keep anything alive.
_MIN_KEEPALIVE = 15.0
_MAX_KEEPALIVE = 3600.0

# A STATUS probe that has not produced a single byte within this long means the
# connection is half-open: the socket still looks alive but the peer is gone.
# The timeout scales with the keep-alive but stays inside [10, 30] seconds.
_PROBE_TIMEOUT_MIN = 10.0
_PROBE_TIMEOUT_MAX = 30.0

# Minimum gap between two commands on the wire. The 2017 firmware needs a
# moment between a command and the keypad sequence that follows it.
_COMMAND_GAP = 0.25

# The receive buffer is a line buffer; a peer that never sends a newline must
# not grow it without bound. 64 KiB is far above any legitimate status dump.
_MAX_BUFFER = 64 * 1024

# How long stop() waits for the worker thread to exit.
_THREAD_JOIN_TIMEOUT = 5.0

# Precompiled once: the parser runs on every received line.
_COMPILED_FORMATS = tuple(
    (re.compile(pattern), fmt) for pattern, fmt in RESPONSE_FORMATS.items()
)

# KEYS carries the user code; the Enter suffix ("E") stays visible so a log
# still shows that a keypad sequence was sent.
_KEYS_LINE = re.compile(r"^(KEYS\s+)(\S+)$", re.IGNORECASE)

# The area state flags that exclude each other: an area message sets exactly one
# of them and clears the rest, so all five take part in "did anything change?".
_AREA_FLAGS = ("armed", "stay_armed", "disarmed", "exit_delay", "stay_exit_delay")


class CrowIPModuleClient:
    """Thread-safe client for the Crow IP Module with reconnect and keep-alive."""

    def __init__(self, *args, **kwargs):
        self.panel = None
        self.host = None
        self.port = None
        self.timeout = 10.0
        self.keepalive = 300.0

        # Positional: (panel, loop) from CrowIPAlarmPanel, or (host, port).
        if args:
            if not isinstance(args[0], str):
                self.panel = args[0]
                if len(args) > 1 and isinstance(args[1], (int, float)):
                    self.port = int(args[1])
            else:
                self.host = str(args[0])
                if len(args) > 1 and args[1] is not None:
                    self.port = int(args[1])

        if kwargs.get("panel") is not None:
            self.panel = kwargs["panel"]
        if kwargs.get("host") is not None:
            self.host = str(kwargs["host"])
        elif kwargs.get("ip") is not None:
            self.host = str(kwargs["ip"])
        if kwargs.get("port") is not None:
            self.port = int(kwargs["port"])
        if kwargs.get("timeout") is not None:
            self.timeout = float(kwargs["timeout"])
        if kwargs.get("keepalive") is not None:
            self.keepalive = float(kwargs["keepalive"])

        # Pull connection details straight off the panel object when present.
        if self.panel is not None:
            if not self.host:
                self.host = str(getattr(self.panel, "host", "") or getattr(self.panel, "_host", "") or "")
            if not self.port:
                self.port = int(getattr(self.panel, "port", 0) or getattr(self.panel, "_port", 0) or 0)
            panel_timeout = getattr(self.panel, "connection_timeout", None)
            if panel_timeout:
                self.timeout = float(panel_timeout)
            panel_keepalive = getattr(self.panel, "keepalive_interval", None)
            if panel_keepalive is not None:
                self.keepalive = float(panel_keepalive)

        if not self.host:
            self.host = "127.0.0.1"
        if not self.port:
            self.port = 5002

        # A keep-alive outside this range cannot work, whatever the entry says.
        self.keepalive = max(_MIN_KEEPALIVE, min(float(self.keepalive), _MAX_KEEPALIVE))

        self._socket = None
        self._send_lock = threading.Lock()
        self._state_lock = threading.Lock()

        self._is_connected = False
        #: The connection state the caller was last told about. Notifications are
        #: only emitted when this changes, so a drop and a quick reconnect cannot
        #: flip every entity to "unavailable" and back for nothing.
        self._reported_connected = False
        self._running = False
        self._thread = None
        self._wakeup = threading.Event()

        self._base_reconnect_delay = _RECONNECT_BASE
        self._reconnect_delay = self._base_reconnect_delay
        self._max_reconnect_delay = _RECONNECT_MAX
        self._stable_connection = _STABLE_CONNECTION
        self._immediate_retries = 0

        # Health / watchdog bookkeeping (monotonic seconds).
        self._last_rx = None
        self._connected_since = None
        self._probe_sent_at = None
        self._last_command_at = None

        # Counters exposed through diagnostics.
        self._reconnect_count = 0
        self._failed_connect_count = 0
        self._consecutive_failed_connects = 0
        self._ever_connected = False
        self._rx_lines = 0
        self._unhandled_lines = 0

    @property
    def probe_timeout(self) -> float:
        """Seconds a STATUS probe may stay unanswered before the link is dead."""
        return max(
            _PROBE_TIMEOUT_MIN,
            min(_PROBE_TIMEOUT_MAX, self.keepalive / 2.0),
        )

    @property
    def diagnostics(self) -> dict:
        """Connection health and counters, safe to serialise to JSON."""
        now = time.monotonic()
        return {
            "connected": self._reported_connected,
            "socket_connected": self._is_connected,
            "seconds_since_last_rx": (
                None if self._last_rx is None else round(now - self._last_rx, 1)
            ),
            "seconds_connected": (
                None
                if self._connected_since is None or not self._is_connected
                else round(now - self._connected_since, 1)
            ),
            "reconnect_count": self._reconnect_count,
            "failed_connect_count": self._failed_connect_count,
            "consecutive_failed_connects": self._consecutive_failed_connects,
            "keepalive": self.keepalive,
            "probe_timeout": self.probe_timeout,
            "rx_lines": self._rx_lines,
            "unhandled_lines": self._unhandled_lines,
        }

    # ------------------------------------------------------------------ #
    # Lifecycle
    # ------------------------------------------------------------------ #
    def start(self):
        """Start the background worker thread (idempotent)."""
        with self._state_lock:
            if self._running and self._thread and self._thread.is_alive():
                _LOGGER.debug("Client worker thread already running.")
                return
            self._running = True
            self._wakeup.clear()
            self._thread = threading.Thread(
                target=self._run_loop, name="CrowIPClientThread", daemon=True
            )
            self._thread.start()

    def stop(self):
        """Stop the worker thread, close the socket, and wait for the thread."""
        _LOGGER.debug("Stop requested for Crow IP client.")
        self._running = False
        self._is_connected = False
        self._wakeup.set()
        self._close_socket()

        thread = self._thread
        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(_THREAD_JOIN_TIMEOUT)
            if thread.is_alive():
                _LOGGER.warning(
                    "Crow IP client thread did not stop within %.0f seconds.",
                    _THREAD_JOIN_TIMEOUT,
                )
        self._thread = None

    def _run_loop(self):
        """Supervised connect/listen/reconnect loop with jittered backoff.

        A dropped link is not announced immediately. A connection that had been
        up for a while is retried straight away, up to
        ``_MAX_IMMEDIATE_RETRIES`` times in a row; if that retry succeeds the
        outage never happened as far as Home Assistant is concerned. Only when
        the retries are exhausted is the disconnect reported and the backoff
        started.
        """
        while self._running:
            attempt_started = time.monotonic()
            connected = self._connect()
            if connected:
                if self._ever_connected:
                    self._reconnect_count += 1
                self._ever_connected = True
                self._notify_connection(True)
                self._reconnect_delay = self._base_reconnect_delay
                self.request_status()
                self._listen_loop()

            if not self._running:
                break

            self._is_connected = False
            self._close_socket()

            uptime = time.monotonic() - attempt_started
            if connected and uptime >= _STABLE_RESET:
                self._immediate_retries = 0
            if (
                connected
                and uptime >= self._stable_connection
                and self._immediate_retries < _MAX_IMMEDIATE_RETRIES
            ):
                self._immediate_retries += 1
                _LOGGER.debug(
                    "Connection to %s:%s dropped after %.1fs - retrying immediately "
                    "(%d/%d).",
                    self.host,
                    self.port,
                    uptime,
                    self._immediate_retries,
                    _MAX_IMMEDIATE_RETRIES,
                )
                continue

            self._immediate_retries = 0
            self._notify_connection(False)

            delay = random.uniform(
                0.0, min(self._reconnect_delay, self._max_reconnect_delay)
            )
            _LOGGER.info(
                "Reconnecting to Crow IP Module in %.1f seconds...", delay
            )
            self._wakeup.wait(delay)
            self._reconnect_delay = min(
                self._reconnect_delay * 2, self._max_reconnect_delay
            )

        _LOGGER.debug("Crow IP client worker loop exited.")

    def _connect(self) -> bool:
        """Open the TCP connection. Returns True on success.

        This does not touch the connection state the caller sees; the supervisor
        decides whether a transition is announced (see ``_run_loop``).
        """
        self._close_socket()
        try:
            _LOGGER.info("Connecting to Crow IP Module at %s:%s", self.host, self.port)
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(self.timeout)
            # Publish the socket before connect() so stop() can abort a connect
            # that is still in progress; otherwise a half-open SYN (the panel was
            # power-cycled mid-reconnect) keeps the worker alive for the whole
            # connection timeout and Home Assistant cannot unload promptly.
            self._socket = sock
            sock.connect((self.host, self.port))
            # Ask the kernel to notice a dead peer even while the application is
            # idle. The STATUS watchdog below stays the primary mechanism because
            # keep-alive settings are platform dependent.
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                if hasattr(socket, "TCP_KEEPIDLE"):
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 30)
                if hasattr(socket, "TCP_KEEPINTVL"):
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10)
                if hasattr(socket, "TCP_KEEPCNT"):
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)
            except OSError as err:  # noqa: PERF203 - keep-alive is best effort
                _LOGGER.debug("Could not configure TCP keep-alive: %s", err)
            # Shorten timeout for the read loop so it services keep-alive/shutdown.
            sock.settimeout(_RECV_TIMEOUT)
            self._socket = sock
            self._is_connected = True
            self._last_rx = time.monotonic()
            self._connected_since = self._last_rx
            self._probe_sent_at = None
            self._consecutive_failed_connects = 0
            _LOGGER.info("Connected to Crow IP Module at %s:%s.", self.host, self.port)
            return True
        except (OSError, socket.timeout) as err:
            self._is_connected = False
            self._close_socket()
            if not self._running:
                # stop() closed the socket under us; this is a shutdown, not an
                # outage, so it must not count as a failed connection attempt.
                return False
            self._failed_connect_count += 1
            self._consecutive_failed_connects += 1
            # The first failure of an outage is worth a warning; retries at
            # warning level would fill the log for the whole outage.
            log = _LOGGER.warning if self._consecutive_failed_connects == 1 else _LOGGER.debug
            log(
                "Failed to connect to Crow IP Module (%s:%s): %s",
                self.host,
                self.port,
                err,
            )
            self._notify_login_timeout()
            self._notify_connect_failed(self._consecutive_failed_connects)
            return False

    def _listen_loop(self):
        """Read and dispatch lines until the connection drops or we stop."""
        buffer = ""
        last_keepalive = time.monotonic()
        while self._running and self._is_connected and self._socket is not None:
            try:
                data = self._socket.recv(1024)
                if not data:
                    _LOGGER.warning("Crow IP Module closed the connection.")
                    break

                self._last_rx = time.monotonic()
                buffer += data.decode("ascii", errors="ignore")
                if len(buffer) > _MAX_BUFFER:
                    # A peer that never sends a newline must not grow the buffer
                    # without bound. Dropping the link resynchronises from the
                    # full status dump the next connection asks for.
                    _LOGGER.warning(
                        "Crow IP Module receive buffer exceeded %d bytes without a "
                        "line break - dropping the connection.",
                        _MAX_BUFFER,
                    )
                    self._is_connected = False
                    self._close_socket()
                    break

                while "\r\n" in buffer or "\n" in buffer:
                    sep = "\r\n" if "\r\n" in buffer else "\n"
                    line, buffer = buffer.split(sep, 1)
                    line = line.strip()
                    if line:
                        self._rx_lines += 1
                        _LOGGER.debug("RX: %s", line)
                        self._dispatch_line(line)

            except socket.timeout:
                now = time.monotonic()
                if (
                    self._probe_sent_at is not None
                    and now - self._probe_sent_at >= self.probe_timeout
                    and (self._last_rx is None or self._last_rx < self._probe_sent_at)
                ):
                    # The probe got no reply at all: the socket still looks open
                    # but the peer is gone. Closing it lets the supervisor
                    # reconnect instead of reporting a healthy dead link forever.
                    _LOGGER.warning(
                        "No response from Crow IP Module for %.0fs after a status "
                        "probe - dropping the connection.",
                        now - self._probe_sent_at,
                    )
                    self._is_connected = False
                    self._close_socket()
                    break
                # Idle tick: send keep-alive STATUS if the interval elapsed.
                if now - last_keepalive >= self.keepalive:
                    if self.request_status():
                        last_keepalive = now
                continue
            except (OSError, socket.error) as err:
                if self._running:
                    _LOGGER.warning("Socket read error: %s", err)
                break
            except Exception as err:  # noqa: BLE001 - never let the thread die silently
                _LOGGER.exception("Unexpected error in Crow read loop: %s", err)
                break

        self._is_connected = False
        self._probe_sent_at = None
        self._close_socket()

    def _close_socket(self):
        """Close the socket, ignoring teardown errors."""
        sock = self._socket
        self._socket = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    @property
    def is_connected(self) -> bool:
        """The raw socket state - True only while a socket is known to work."""
        return self._is_connected

    @property
    def connected(self) -> bool:
        """The connection state most recently reported to the caller.

        Unlike :attr:`is_connected` this does not dip while a dropped link is
        being retried, which is what entity availability follows.
        """
        return self._reported_connected

    # ------------------------------------------------------------------ #
    # Connection-state notifications (drive HA availability / refresh)
    # ------------------------------------------------------------------ #
    def _notify_connection(self, connected: bool):
        """Announce a connection transition - at most once per state.

        Home Assistant is only told when the state really changes. A module that
        drops and is back a second later therefore produces no ``unavailable`` /
        ``available`` pair, and a repeated report is not forwarded twice.
        """
        connected = bool(connected)
        with self._state_lock:
            if connected == self._reported_connected:
                return
            self._reported_connected = connected
        if connected:
            self._consecutive_failed_connects = 0
        cb = getattr(self.panel, "callback_connected", None) if self.panel else None
        if callable(cb):
            try:
                cb(connected)
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("Error in connected callback: %s", err)

    def _notify_login_timeout(self):
        cb = getattr(self.panel, "callback_login_timeout", None) if self.panel else None
        if callable(cb):
            try:
                cb(False)
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("Error in login-timeout callback: %s", err)

    def _notify_connect_failed(self, consecutive_failures: int):
        """Report a failed connect attempt and how many failed in a row."""
        cb = (
            getattr(self.panel, "callback_connect_failed", None)
            if self.panel
            else None
        )
        if callable(cb):
            try:
                cb(consecutive_failures)
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("Error in connect-failed callback: %s", err)

    @staticmethod
    def _redact_command(data: str) -> str:
        """Mask the user code in a ``KEYS <code>E`` command."""
        match = _KEYS_LINE.match(data)
        if match is None:
            return data
        prefix, keys = match.groups()
        # Keep the trailing Enter marker ("E") visible, mask the code itself.
        if keys.upper().endswith("E"):
            return f"{prefix}****{keys[-1]}"
        return f"{prefix}****"

    # ------------------------------------------------------------------ #
    # Sending
    # ------------------------------------------------------------------ #
    def send_data(self, data: str) -> bool:
        """Send a raw string, appending the CR/LF terminator.

        Blocks for at most the command gap plus the socket send timeout, so it
        must run in an executor, never on the event loop.
        """
        if not self._is_connected or self._socket is None:
            _LOGGER.warning(
                "Cannot send '%s': not connected.", self._redact_command(data)
            )
            return False
        payload = (data + "\r\n").encode("ascii")
        try:
            with self._send_lock:
                if self._last_command_at is not None:
                    remaining = _COMMAND_GAP - (
                        time.monotonic() - self._last_command_at
                    )
                    if remaining > 0:
                        time.sleep(remaining)
                self._socket.sendall(payload)
                self._last_command_at = time.monotonic()
            _LOGGER.debug("TX: %s", self._redact_command(data))
            return True
        except (OSError, socket.error) as err:
            _LOGGER.error(
                "Failed to send '%s': %s. Dropping connection.",
                self._redact_command(data),
                err,
            )
            self._is_connected = False
            self._close_socket()
            return False

    def send_command(self, code: str, data: str = "") -> bool:
        """Format a command per the Crow protocol and send it.

        `code` is a key in COMMANDS. Empty data yields "<CMD> "; the OO output
        command concatenates its argument with no space ("OO1"); everything
        else uses "<CMD> <data>".
        """
        if code not in COMMANDS:
            _LOGGER.error("Unknown command key: %s", code)
            return False
        cmd = COMMANDS[code]
        if data == "":
            to_send = cmd + " "
        elif cmd == "OO":
            to_send = cmd + data
        else:
            to_send = cmd + " " + data
        return self.send_data(to_send)

    def request_status(self) -> bool:
        """Ask the panel for a full status dump (also used as keep-alive)."""
        ok = self.send_command("status", "")
        if ok:
            self._probe_sent_at = time.monotonic()
        return ok

    # ------------------------------------------------------------------ #
    # Public commands (called by CrowIPAlarmPanel)
    # ------------------------------------------------------------------ #
    def arm_stay(self) -> bool:
        return self.send_command("stay", "")

    def arm_away(self) -> bool:
        return self.send_command("arm", "")

    def disarm(self, code) -> bool:
        ok = self.send_command("disarm", str(code) + "E")
        self.request_status()
        return ok

    def send_keys(self, keys) -> bool:
        return self.send_command("keys", str(keys) + "E")

    def panic_alarm(self, panic_type) -> bool:
        return self.send_command("panic", "")

    def toggle_output(self, output_number) -> bool:
        return self.send_command("toogle_output_x", str(output_number))

    def toggle_chime(self) -> bool:
        return self.send_command("toggle_chime", "")

    def activate_relay(self, relay_no) -> bool:
        if int(relay_no) == 1:
            return self.send_command("relay_1_on", "")
        return self.send_command("relay_2_on", "")

    # ------------------------------------------------------------------ #
    # Receiving / parsing
    # ------------------------------------------------------------------ #
    def _dispatch_line(self, line: str):
        """Parse one line, update panel state, and invoke the HA callback.

        A line that reports a state the panel already has is dropped here. The
        module repeats its entire status after every ``STATUS`` probe, and
        forwarding those repeats would rewrite every affected entity - and every
        recorder row - for nothing. A handler returns ``None`` for "no change".
        """
        parsed = self._parse_line(line)
        if not parsed:
            return

        result = None
        handler = getattr(self, parsed.get("handler", ""), None)
        if callable(handler):
            try:
                result = handler(parsed)
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("Error in handler %s: %s", parsed.get("handler"), err)
                return
        if result is None:
            return

        callback = getattr(self.panel, parsed.get("callback", ""), None) if self.panel else None
        if callable(callback):
            try:
                callback(result)
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("Error in callback %s: %s", parsed.get("callback"), err)

    def _parse_line(self, raw: str) -> dict:
        """Match a line against the protocol table and build a parsed record.

        Patterns are anchored with ``fullmatch``: the previous prefix match let
        ``ZBY1`` also match the shorter ``ZB`` style patterns and could route a
        line to the wrong handler.
        """
        result = {}
        if not raw:
            return result
        for pattern, fmt in _COMPILED_FORMATS:
            match = pattern.fullmatch(raw)
            if not match:
                continue
            result["attribute"] = fmt["attr"]
            result["name"] = fmt["name"]
            result["status"] = fmt["status"]
            result["handler"] = "handle_%s" % fmt["handler"]
            result["callback"] = "callback_%s" % fmt["handler"]
            if fmt["handler"] == "area_state_change":
                result["area"] = fmt["area"]
            result["data"] = match.group("data") if match.groupdict().get("data") else ""
            break

        if not result:
            self._unhandled_lines += 1
            _LOGGER.debug("Unhandled line from Crow IP Module: %s", raw)
        return result

    def handle_system_state_change(self, msg):
        status = self.panel.system_state["status"]
        attribute = msg["attribute"]
        if status.get(attribute) == msg["status"]:
            return None
        _LOGGER.debug("System state %s -> %s", msg["name"], msg["status"])
        status[attribute] = msg["status"]
        return attribute

    def handle_output_state_change(self, msg):
        output_number = msg["data"]
        state = self.panel.output_state.get(int(output_number))
        if state is None:
            return None
        status = state["status"]
        attribute = msg["attribute"]
        if status.get(attribute) == msg["status"]:
            return None
        _LOGGER.debug("Output state %s -> %s", msg["name"], msg["status"])
        status[attribute] = msg["status"]
        return output_number

    def handle_area_state_change(self, msg):
        area_idx = int(msg["area"])
        area_label = "A" if area_idx == 1 else "B"
        status = self.panel.area_state[area_idx]["status"]

        before = (
            tuple(status.get(flag, False) for flag in _AREA_FLAGS),
            status.get("alarm", False),
            status.get("alarm_zone", ""),
            frozenset(status.get("alarm_zones") or ()),
        )

        # A new area state message is exclusive: clear the others first.
        for flag in _AREA_FLAGS:
            status[flag] = False
        status[msg["attribute"]] = msg["status"]

        if status["disarmed"]:
            status["alarm"] = False
            status["alarm_zone"] = ""
            status["alarm_zones"] = set()

        after = (
            tuple(status.get(flag, False) for flag in _AREA_FLAGS),
            status.get("alarm", False),
            status.get("alarm_zone", ""),
            frozenset(status.get("alarm_zones") or ()),
        )
        if before == after:
            return None

        _LOGGER.debug("Area %s state %s -> %s", area_label, msg["name"], msg["status"])
        return area_label

    def handle_zone_state_change(self, msg):
        zone_number = msg["data"]
        zone_int = int(zone_number)
        state = self.panel.zone_state.get(zone_int)
        if state is None:
            return None
        status = state["status"]
        attribute = msg["attribute"]
        if status.get(attribute) == msg["status"]:
            return None

        _LOGGER.debug("Zone %s state %s -> %s", zone_number, msg["name"], msg["status"])
        status[attribute] = msg["status"]

        if attribute == "alarm":
            if msg["status"]:
                area_idx = self.panel.zone_area(zone_int)
                area_status = self.panel.area_state[area_idx]["status"]
                area_status.setdefault("alarm_zones", set()).add(zone_int)
                area_status["alarm"] = True
                area_status["alarm_zone"] = zone_number
                self._notify_area_change(area_idx)
            else:
                # A restore must only clear the area when no other zone in it is
                # still in alarm. Restoring one of two alarmed zones used to
                # report the whole area as disarmed.
                for area_idx, area in self.panel.area_state.items():
                    area_status = area["status"]
                    alarm_zones = area_status.setdefault("alarm_zones", set())
                    if zone_int not in alarm_zones:
                        continue
                    alarm_zones.discard(zone_int)
                    if not alarm_zones:
                        area_status["alarm"] = False
                        area_status["alarm_zone"] = ""
                    else:
                        area_status["alarm_zone"] = str(max(alarm_zones))
                    self._notify_area_change(area_idx)

        return zone_number

    def _notify_area_change(self, area_idx: int) -> None:
        """Tell the area entities of one area that their state changed."""
        cb = getattr(self.panel, "callback_area_state_change", None)
        if not callable(cb):
            return
        label = "A" if area_idx == 1 else "B"
        try:
            cb(label)
        except Exception as err:  # noqa: BLE001
            _LOGGER.error("Error invoking area callback: %s", err)
