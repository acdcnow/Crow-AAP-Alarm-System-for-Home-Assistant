import logging
from .crow_base_client import CrowIPModuleClient
from .status_state import StatusState

_LOGGER = logging.getLogger(__name__)
COMMAND_ERR = "Cannot run this command while disconnected. Please run start() first."

class CrowIPAlarmPanel():
    """This class represents Crow IP Module alarm panel."""
        
    def __init__(self, host, port=5002, code='0000',
                 keepAliveInterval=30, eventLoop=None,
                 connectionTimeout=10):
        _LOGGER.debug(f"Initializing CrowIPAlarmPanel: Host={host}, Port={port}, Timeout={connectionTimeout}")
        self._host = host
        self._port = port
        self._connectionTimeout = connectionTimeout
    
        self._code = code
        self._keepAliveInterval = keepAliveInterval
        self._maxZones = 16
        self._maxOutputs = 8
        self._maxAreas = 2
        self._client = None
        self._eventLoop = eventLoop

        self._zoneState = StatusState.get_initial_zone_state(self._maxZones)
        self._areaState = StatusState.get_initial_area_state(self._maxAreas)
        self._systemState = StatusState.get_initial_system_state()
    
        self._outputState = StatusState.get_initial_output_state(self._maxOutputs)

        # Zone -> area mapping from the config entry. A zone that is not mapped
        # belongs to Area A, which is what every single-area installation
        # expects and what the driver assumed before mapping existed.
        self._zoneAreas = {}

        self._zoneStateChangeCallback = self._defaultCallback
        self._areaStateChangeCallback = self._defaultCallback
        self._systemStateChangeCallback = self._defaultCallback
        self._outputStateChangeCallback = self._defaultCallback
        self._commandResponseCallback = self._defaultCallback
        self._connectedCallback = self._defaultCallback
        self._connectFailedCallback = self._defaultCallback

        self._loginTimeoutCallback = self._defaultCallback

        # Logging config removed here to respect Home Assistant's logging system
        # logging.basicConfig(**loggingconfig) 

    @property
    def host(self):
        return self._host
        
    @property
    def port(self):
        return self._port

    @property
    def connection_timeout(self):
        return self._connectionTimeout
        
    @property
    def code(self):
        return self._code
                
    @property
    def keepalive_interval(self):
        return self._keepAliveInterval

    @property
    def zone_state(self):
        return self._zoneState

    @property
    def area_state(self):
        return self._areaState

    @property
    def system_state(self):
        return self._systemState

    @property
    def output_state(self):
        return self._outputState

    @property
    def is_connected(self):
        """Return True when the underlying client has a live connection."""
        return bool(self._client and self._client.is_connected)

    @property
    def connected(self):
        """Return the connection state most recently reported to the caller.

        ``is_connected`` is the raw socket state and can dip for a moment while a
        dropped link is retried. Entity availability follows this property, which
        only changes on a real transition - so a short network blip no longer
        makes every entity flap to *Unavailable* and back.
        """
        return bool(self._client and self._client.connected)

    @property
    def client_diagnostics(self) -> dict:
        """Connection health and counters from the transport thread."""
        if not self._client:
            return {}
        return getattr(self._client, "diagnostics", {})

    @property
    def zone_areas(self) -> dict[int, int]:
        """Return the configured zone -> area map (1-based)."""
        return dict(self._zoneAreas)

    @zone_areas.setter
    def zone_areas(self, value) -> None:
        mapping = {}
        for zone, area in (value or {}).items():
            try:
                mapping[int(zone)] = 2 if int(area) == 2 else 1
            except (TypeError, ValueError):
                continue
        self._zoneAreas = mapping

    def zone_area(self, zone_number: int) -> int:
        """Return the area a zone belongs to (default Area A)."""
        return self._zoneAreas.get(int(zone_number), 1)

    @property
    def callback_connected(self):
        return self._connectedCallback

    @callback_connected.setter
    def callback_connected(self, value):
        _LOGGER.debug("Setting connected callback")
        self._connectedCallback = value

    @property
    def callback_connect_failed(self):
        """Called with the consecutive failed-connect count."""
        return self._connectFailedCallback

    @callback_connect_failed.setter
    def callback_connect_failed(self, value):
        self._connectFailedCallback = value

    @property
    def callback_login_timeout(self):
        return self._loginTimeoutCallback

    @callback_login_timeout.setter
    def callback_login_timeout(self, value):
        self._loginTimeoutCallback = value

    @property
    def callback_command_response(self):
        return self._commandResponseCallback

    @callback_command_response.setter
    def callback_command_response(self, value):
        self._commandResponseCallback = value

    @property
    def callback_zone_state_change(self):
        return self._zoneStateChangeCallback

    @callback_zone_state_change.setter
    def callback_zone_state_change(self, value):
        self._zoneStateChangeCallback = value

    @property
    def callback_area_state_change(self):
        return self._areaStateChangeCallback

    @callback_area_state_change.setter
    def callback_area_state_change(self, value):
        self._areaStateChangeCallback = value

    @property
    def callback_system_state_change(self):
        return self._systemStateChangeCallback

    @callback_system_state_change.setter
    def callback_system_state_change(self, value):
        self._systemStateChangeCallback = value
        
    @property
    def callback_output_state_change(self):
        return self._outputStateChangeCallback

    @callback_output_state_change.setter
    def callback_output_state_change(self, value):
        self._outputStateChangeCallback = value

    def _defaultCallback(self, data):
        """This is the callback that occurs when the client doesn't subscribe."""
        _LOGGER.debug("Callback triggered but no client subscribed (DefaultCallback). Data: %s", data)	    

    def start(self):
        """Connect to the Crow IP Module, and listen for events to occur."""
        _LOGGER.info(f"Connecting to Crow IP Module on host: {self._host}, port: {self._port}")
        self._client = CrowIPModuleClient(self, self._eventLoop)
        self._client.start()
        
    def stop(self):
        """Shut down and close our connection to the Crow IP Module."""
        if self._client:
            _LOGGER.info("Disconnecting from the Crow IP Module...")
            self._client.stop()
            self._client = None
        else:
            _LOGGER.debug("Stop called but no active client.")

    def arm_away(self):
        """Public method to arm/stay a partition."""
        _LOGGER.debug("Public API: arm_away called")
        if self._client:
            return bool(self._client.arm_away())
        _LOGGER.error(COMMAND_ERR)
        return False

    def arm_stay(self):
        """Public method to arm/away a partition."""
        _LOGGER.debug("Public API: arm_stay called")
        if self._client:
            return bool(self._client.arm_stay())
        _LOGGER.error(COMMAND_ERR)
        return False

    def disarm(self, code):
        """Public method to disarm a partition."""
        _LOGGER.debug("Public API: disarm called")
        if self._client:
            return bool(self._client.disarm(code))
        _LOGGER.error(COMMAND_ERR)
        return False

    def send_keypress(self, code):
        """Public method to send keys."""
        _LOGGER.debug(f"Public API: send_keypress called with code length {len(str(code))}")
        if self._client:
            return bool(self._client.send_keys(code))
        _LOGGER.error(COMMAND_ERR)
        return False

    def panic_alarm(self, panic_type):
        """Public method to raise a panic alarm."""
        _LOGGER.debug("Public API: panic_alarm called")
        if self._client:
            return bool(self._client.panic_alarm(panic_type))
        _LOGGER.error(COMMAND_ERR)
        return False

    def command_output(self, outputNumber):
        """Public method to activate an output"""
        _LOGGER.debug(f"Public API: command_output called for output {outputNumber}")
        if self._client:
            return bool(self._client.toggle_output(outputNumber))
        _LOGGER.error(COMMAND_ERR)
        return False

    def toggle_chime(self):
        """Public method to toggle the keypad chime."""
        _LOGGER.debug("Public API: toggle_chime called")
        if self._client:
            return bool(self._client.toggle_chime())
        _LOGGER.error(COMMAND_ERR)
        return False

    def relay_on(self, relayNo):
        """Public method to activate relay 1."""
        _LOGGER.debug(f"Public API: relay_on called for relay {relayNo}")
        if self._client:
            return bool(self._client.activate_relay(relayNo))
        _LOGGER.error(COMMAND_ERR)
        return False
