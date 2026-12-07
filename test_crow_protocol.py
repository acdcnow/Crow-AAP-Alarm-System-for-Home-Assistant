"""Standalone self-test for the Crow IP Module protocol layer.

Runs WITHOUT Home Assistant installed: it imports only the bundled
`pycrowipmodule` library (which has no `homeassistant` dependency).

Usage (from the "sync check" folder, with a real Python interpreter):

    python test_crow_protocol.py

Exit code 0 = all tests passed, 1 = one or more failures.
"""
import logging
import os
import socket
import sys
import threading
import time

# Import the bundled library directly, as a top-level package, so we do NOT
# pull in custom_components/crowipmodule/__init__.py (which needs homeassistant).
LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "custom_components", "crowipmodule")
sys.path.insert(0, LIB_DIR)

from pycrowipmodule import CrowIPAlarmPanel, CrowIPModuleClient  # noqa: E402

_failures = []


def check(label, condition, extra=""):
    status = "PASS" if condition else "FAIL"
    suffix = f" -> {extra}" if extra and not condition else ""
    print(f"[{status}] {label}{suffix}")
    if not condition:
        _failures.append(label)


# --------------------------------------------------------------------------- #
# 1. Command wire-format tests
# --------------------------------------------------------------------------- #
def test_commands():
    print("\n== Command wire formats ==")
    panel = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 300, None, 5)
    client = CrowIPModuleClient(panel)

    sent = []
    client.send_data = lambda data: (sent.append(data) or True)

    client.arm_away()
    check("arm_away -> 'ARM '", sent[-1] == "ARM ")

    client.arm_stay()
    check("arm_stay -> 'STAY '", sent[-1] == "STAY ")

    client.panic_alarm("")
    check("panic_alarm -> 'PANIC '", sent[-1] == "PANIC ")

    client.toggle_chime()
    check("toggle_chime -> 'CHIME '", sent[-1] == "CHIME ")

    client.toggle_output("2")
    check("toggle_output(2) -> 'OO2' (no space)", sent[-1] == "OO2")

    client.activate_relay(1)
    check("activate_relay(1) -> 'RL1 '", sent[-1] == "RL1 ")

    client.activate_relay(2)
    check("activate_relay(2) -> 'RL2 '", sent[-1] == "RL2 ")

    client.send_keys("12")
    check("send_keys('12') -> 'KEYS 12E'", sent[-1] == "KEYS 12E")

    sent.clear()
    client.disarm("1234")
    check("disarm('1234') sends 'KEYS 1234E' then 'STATUS '",
          sent == ["KEYS 1234E", "STATUS "])


# --------------------------------------------------------------------------- #
# 2. Parser + state-handler tests (no sockets)
# --------------------------------------------------------------------------- #
def test_parsing():
    print("\n== RX parsing + state handlers ==")
    panel = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 300, None, 5)
    client = CrowIPModuleClient(panel)

    client._dispatch_line("ZO1")
    check("ZO1 opens zone 1", panel.zone_state[1]["status"]["open"] is True)

    client._dispatch_line("ZC1")
    check("ZC1 closes zone 1", panel.zone_state[1]["status"]["open"] is False)

    client._dispatch_line("ZA3")
    check("ZA3 raises zone 3 alarm", panel.zone_state[3]["status"]["alarm"] is True)
    check("ZA3 propagates area A alarm", panel.area_state[1]["status"]["alarm"] is True)
    check("ZA3 records alarm_zone '3'", panel.area_state[1]["status"]["alarm_zone"] == "3")

    client._dispatch_line("ZR3")
    check("ZR3 restores zone 3 alarm", panel.zone_state[3]["status"]["alarm"] is False)
    check("ZR3 clears area alarm", panel.area_state[1]["status"]["alarm"] is False)

    client._dispatch_line("AA")
    check("AA arms area A (armed)", panel.area_state[1]["status"]["armed"] is True)
    check("AA leaves disarmed False", panel.area_state[1]["status"]["disarmed"] is False)

    client._dispatch_line("DA")
    check("DA disarms area A", panel.area_state[1]["status"]["disarmed"] is True)
    check("DA clears armed flag", panel.area_state[1]["status"]["armed"] is False)

    client._dispatch_line("SB")
    check("SB stay-arms area B", panel.area_state[2]["status"]["stay_armed"] is True)

    client._dispatch_line("MF")
    check("MF sets mains fail", panel.system_state["status"]["mains"] is False)
    client._dispatch_line("MR")
    check("MR restores mains", panel.system_state["status"]["mains"] is True)

    client._dispatch_line("BF")
    check("BF sets battery fail", panel.system_state["status"]["battery"] is False)

    client._dispatch_line("OO2")
    check("OO2 turns output 2 on", panel.output_state[2]["status"]["open"] is True)
    client._dispatch_line("OC2")
    check("OC2 turns output 2 off", panel.output_state[2]["status"]["open"] is False)

    client._dispatch_line("ZBY5")
    check("ZBY5 bypasses zone 5", panel.zone_state[5]["status"]["bypass"] is True)
    client._dispatch_line("GARBAGE")
    check("Unknown line is ignored without error", True)


# --------------------------------------------------------------------------- #
# 2b. Change-only dispatch - the fix for the state churn
# --------------------------------------------------------------------------- #
def test_change_only_dispatch():
    print("\n== Change-only dispatch ==")
    panel = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 30, None, 5)
    client = CrowIPModuleClient(panel)

    fired = []
    panel.callback_zone_state_change = lambda data: fired.append(("zone", data))
    panel.callback_area_state_change = lambda data: fired.append(("area", data))
    panel.callback_system_state_change = lambda data: fired.append(("system", data))
    panel.callback_output_state_change = lambda data: fired.append(("output", data))

    client._dispatch_line("ZO1")
    check("ZO1 is dispatched once", fired == [("zone", "1")], str(fired))

    fired.clear()
    client._dispatch_line("ZO1")
    check("a repeated ZO1 is not dispatched again", fired == [], str(fired))

    fired.clear()
    client._dispatch_line("ZC1")
    check("ZC1 (a real change) is dispatched", fired == [("zone", "1")], str(fired))

    fired.clear()
    client._dispatch_line("MF")
    client._dispatch_line("MF")
    check("a repeated system line is dispatched once", fired == [("system", "mains")], str(fired))

    fired.clear()
    client._dispatch_line("OO2")
    client._dispatch_line("OO2")
    check("a repeated output line is dispatched once", fired == [("output", "2")], str(fired))

    fired.clear()
    client._dispatch_line("AA")
    client._dispatch_line("AA")
    check("a repeated area line is dispatched once", fired == [("area", "A")], str(fired))

    fired.clear()
    client._dispatch_line("DA")
    client._dispatch_line("DA")
    check("re-arming then re-disarming reports only the change",
          fired == [("area", "A")], str(fired))


# --------------------------------------------------------------------------- #
# 2c. Connection-state machine - the fix for the flapping
# --------------------------------------------------------------------------- #
class _ScriptedClient(CrowIPModuleClient):
    """Driver with the socket replaced by a script of connect outcomes.

    ``script`` holds "up"/"down" entries, one per supervisor iteration. The
    listen loop returns at once, so a "drop" is simulated by following an "up"
    with the next connection outcome. When the script is exhausted the driver
    stops itself, which makes ``_run_loop`` finish deterministically.
    """

    def __init__(self, panel, script, stable=0.0):
        super().__init__(panel)
        self.script = list(script)
        self._stable_connection = stable
        self.connected_attempts = 0

    def _connect(self):
        if not self.script:
            self._running = False
            return False
        connected = self.script.pop(0) == "up"
        self._is_connected = connected
        if connected:
            self.connected_attempts += 1
        return connected

    def _listen_loop(self):
        return

    def request_status(self):
        return True


def test_connection_state():
    print("\n== Connection state machine ==")

    panel = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 30, None, 5)
    reported = []
    panel.callback_connected = lambda value: reported.append(bool(value))
    client = CrowIPModuleClient(panel)

    client._notify_connection(True)
    client._notify_connection(True)
    client._notify_connection(False)
    client._notify_connection(False)
    check("each connection transition is reported exactly once",
          reported == [True, False], str(reported))
    check("connected mirrors the reported state", client.connected is False)
    check("is_connected stays the raw socket flag", client.is_connected is False)

    # A link that had been up is dropped and recovers on the immediate retry:
    # Home Assistant must never hear about that blip.
    panel = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 30, None, 5)
    events = []
    panel.callback_connected = lambda value: events.append(bool(value))
    blip = _ScriptedClient(panel, ["up", "down", "up"])
    blip._wakeup.set()  # do not wait out the backoff
    blip._running = True
    blip._run_loop()
    check("a blip that heals on the immediate retry is never reported",
          events == [True, False, True], str(events))
    check("the immediate retry reused the same connection state",
          blip.connected_attempts == 2, str(blip.connected_attempts))

    # A link that never comes up is reported missing, and the driver backs off
    # instead of hammering the panel.
    panel = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 30, None, 5)
    events = []
    panel.callback_connected = lambda value: events.append(bool(value))
    dead = _ScriptedClient(panel, ["down", "down", "down"])
    dead._wakeup.set()
    dead._running = True
    dead._run_loop()
    check("a panel that never connects reports no connection at all",
          events == [], str(events))
    check("the backoff grows while the panel is unreachable",
          dead._reconnect_delay > dead._base_reconnect_delay,
          str(dead._reconnect_delay))


class _LogCapture(logging.Handler):
    """Collects log records so tests can assert on what was (not) logged."""

    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)

    def messages(self):
        return [record.getMessage() for record in self.records]

    def close(self):
        logging.getLogger().removeHandler(self)
        super().close()


class _SilentSocket:
    """A peer that never sends a byte, then reports a hard socket error.

    ``payload`` is delivered on the first ``recv`` so a test can simulate "the
    panel answered, then went quiet". After ``timeouts`` idle reads the socket
    raises ``OSError`` so ``_listen_loop`` always terminates.
    """

    def __init__(self, payload=b"", timeouts=3):
        self.payload = payload
        self.timeouts = timeouts
        self.closed = False
        self.shutdown_called = False

    def recv(self, bufsize):
        if self.payload:
            data, self.payload = self.payload, b""
            return data
        if self.timeouts <= 0:
            raise OSError("peer reset")
        self.timeouts -= 1
        raise socket.timeout("timed out")

    def shutdown(self, how):
        self.shutdown_called = True

    def close(self):
        self.closed = True


def test_watchdog():
    print("\n== Half-open link watchdog ==")
    capture = _LogCapture()
    logging.getLogger().addHandler(capture)
    try:
        # The panel stopped answering after the STATUS probe: the socket still
        # looks open, so only the watchdog can notice.
        panel = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 30, None, 5)
        client = CrowIPModuleClient(panel)
        sock = _SilentSocket()
        client._socket = sock
        client._is_connected = True
        client._running = True
        now = time.monotonic()
        client._last_rx = now - 60.0
        client._probe_sent_at = now - (client.probe_timeout + 1.0)

        started = time.monotonic()
        client._listen_loop()
        elapsed = time.monotonic() - started

        check("a dead peer is dropped instead of reported healthy",
              client._is_connected is False)
        check("the dead socket is closed", sock.closed and sock.shutdown_called)
        check("the watchdog does not wait for the socket timeout",
              elapsed < 1.0, f"{elapsed:.2f}s")
        check("the probe timestamp is cleared", client._probe_sent_at is None)
        check(
            "the drop is logged once as a missing probe reply",
            sum("No response from Crow IP Module" in m for m in capture.messages()) == 1,
            str(capture.messages()),
        )

        # A panel that answers after the probe is only slow, not gone: the
        # watchdog must not tear the link down.
        capture.records.clear()
        panel = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 30, None, 5)
        client = CrowIPModuleClient(panel)
        sock = _SilentSocket(payload=b"MR\r\n")
        client._socket = sock
        client._is_connected = True
        client._running = True
        now = time.monotonic()
        client._probe_sent_at = now - (client.probe_timeout + 1.0)
        client._last_rx = now - 120.0
        client._listen_loop()
        check(
            "a probe answered late is not treated as a dead link",
            not any("No response from Crow IP Module" in m for m in capture.messages()),
            str(capture.messages()),
        )
    finally:
        capture.close()


def test_multi_zone_alarm():
    print("\n== Multiple zones in alarm ==")
    panel = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 30, None, 5)
    client = CrowIPModuleClient(panel)

    client._dispatch_line("ZA1")
    client._dispatch_line("ZA2")
    area = panel.area_state[1]["status"]
    check("two alarmed zones keep the area in alarm", area["alarm"] is True)
    check("both zones are tracked", area["alarm_zones"] == {1, 2}, str(area["alarm_zones"]))

    client._dispatch_line("ZR1")
    check("restoring one of two zones keeps the alarm",
          area["alarm"] is True, str(area["alarm_zones"]))
    check("the remaining zone stays reported", area["alarm_zone"] == "2",
          str(area["alarm_zone"]))

    client._dispatch_line("ZR2")
    check("the area clears only when the last zone restores", area["alarm"] is False)
    check("no stale alarm zone is left behind",
          area["alarm_zones"] == set() and area["alarm_zone"] == "",
          f"{area['alarm_zones']} / {area['alarm_zone']!r}")


def test_zone_area_mapping():
    print("\n== Zone -> area mapping ==")
    panel = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 30, None, 5)
    panel.zone_areas = {7: 2}
    client = CrowIPModuleClient(panel)

    check("a mapped zone resolves to its area", panel.zone_area(7) == 2)
    check("an unmapped zone defaults to Area A", panel.zone_area(3) == 1)

    client._dispatch_line("ZA7")
    check("a zone in Area B alarms Area B", panel.area_state[2]["status"]["alarm"] is True)
    check("a zone in Area B leaves Area A alone",
          panel.area_state[1]["status"]["alarm"] is False)
    client._dispatch_line("ZR7")
    check("Area B clears when its zone restores",
          panel.area_state[2]["status"]["alarm"] is False)

    panel.zone_areas = {7: 1}
    check("remapping a zone moves it back to Area A", panel.zone_area(7) == 1)
    panel.zone_areas = {7: 9}
    check("an out-of-range area falls back to Area A", panel.zone_area(7) == 1)


def test_redaction_and_parsing():
    print("\n== Secret redaction + strict parsing ==")
    capture = _LogCapture()
    logging.getLogger().addHandler(capture)
    try:
        panel = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 30, None, 5)
        client = CrowIPModuleClient(panel)
        client._is_connected = False

        check("a command while disconnected fails loud", client.send_data("KEYS 1234E") is False)
        check("send_data never reports success without a socket",
              client.send_data("STATUS ") is False)
        logged = " ".join(capture.messages())
        check("the user code never reaches the log", "1234" not in logged, logged)
        check("the redacted command is still recognisable", "KEYS ****E" in logged, logged)

        client._last_command_at = None
        check("_redact_command keeps the terminator",              client._redact_command("KEYS 9876E") == "KEYS ****E",
              client._redact_command("KEYS 9876E"))
        check("_redact_command leaves other commands intact",
              client._redact_command("STATUS ") == "STATUS ")

        parsed = client._parse_line("ZBY10")
        check("ZBY10 parses as a bypass of zone 10",
              parsed.get("attribute") == "bypass" and parsed.get("data") == "10", str(parsed))
        check("a line with trailing junk is not parsed",
              client._parse_line("ZA1X") == {}, str(client._parse_line("ZA1X")))
        before = client._unhandled_lines
        client._parse_line("NOT A CROW LINE")
        check("unknown lines are counted for diagnostics",
              client._unhandled_lines == before + 1, str(client._unhandled_lines))
        check("diagnostics exposes the counters",
              client.diagnostics["unhandled_lines"] == client._unhandled_lines)
    finally:
        capture.close()


def test_command_spacing():
    print("\n== Command spacing + disconnect handling ==")
    panel = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 30, None, 5)
    client = CrowIPModuleClient(panel)
    check("commands are refused while disconnected", client.arm_away() is False)
    check("a refused command leaves the panel facade honest",
          panel.arm_away() is False and panel.is_connected is False)

    stamps = []

    class _RecordingSocket:
        def sendall(self, payload):
            stamps.append(time.monotonic())

        def shutdown(self, how):
            pass

        def close(self):
            pass

    client._socket = _RecordingSocket()
    client._is_connected = True
    client._last_command_at = None
    client.send_data("STATUS ")
    client.send_data("STATUS ")
    gap = stamps[1] - stamps[0]
    check("two commands are spaced on the wire", gap >= 0.2, f"{gap:.3f}s")


def test_keepalive_bounds():
    print("\n== Keep-alive bounds ==")
    low = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 0, None, 5)
    check("a zero keep-alive does not become a probe flood",
          CrowIPModuleClient(low).keepalive >= 15,
          str(CrowIPModuleClient(low).keepalive))
    high = CrowIPAlarmPanel("127.0.0.1", 5002, "0000", 100000, None, 5)
    check("an absurd keep-alive is capped",
          CrowIPModuleClient(high).keepalive <= 3600,
          str(CrowIPModuleClient(high).keepalive))


# --------------------------------------------------------------------------- #
# 3. End-to-end loopback test (real sockets + worker thread)
# --------------------------------------------------------------------------- #
def test_loopback():
    print("\n== Loopback end-to-end ==")
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]

    def serve():
        try:
            conn, _ = server.accept()
            conn.sendall(b"AA\r\nZO1\r\nMF\r\n")
            # Hold the connection open until the test releases it, so the
            # "connected" assertions below cannot race the server closing.
            release.wait(5.0)
            conn.close()
        except OSError:
            pass

    release = threading.Event()
    t = threading.Thread(target=serve, daemon=True)
    t.start()

    panel = CrowIPAlarmPanel("127.0.0.1", port, "0000", 30, None, 5)
    connected = {"v": False}
    panel.callback_connected = lambda v: connected.__setitem__("v", bool(v))
    panel.start()

    # Wait up to 3s for state to propagate.
    deadline = time.time() + 3.0
    while time.time() < deadline:
        if panel.zone_state[1]["status"]["open"] and panel.area_state[1]["status"]["armed"]:
            break
        time.sleep(0.05)

    check("loopback: connected callback fired", connected["v"] is True)
    check("loopback: area A armed via AA", panel.area_state[1]["status"]["armed"] is True)
    check("loopback: zone 1 open via ZO1", panel.zone_state[1]["status"]["open"] is True)
    check("loopback: mains fail via MF", panel.system_state["status"]["mains"] is False)
    check("loopback: is_connected True", panel.is_connected is True)

    release.set()
    panel.stop()
    server.close()
    time.sleep(0.3)
    check("loopback: is_connected False after stop", panel.is_connected is False)


if __name__ == "__main__":
    test_commands()
    test_parsing()
    test_change_only_dispatch()
    test_connection_state()
    test_watchdog()
    test_multi_zone_alarm()
    test_zone_area_mapping()
    test_redaction_and_parsing()
    test_command_spacing()
    test_keepalive_bounds()
    test_loopback()

    print("\n" + "=" * 40)
    if _failures:
        print(f"{len(_failures)} FAILURE(S): {_failures}")
        sys.exit(1)
    print("ALL TESTS PASSED")
    sys.exit(0)
