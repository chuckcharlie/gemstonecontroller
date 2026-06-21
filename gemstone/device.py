"""Interface-agnostic Gemstone controller model.

A :class:`GemstoneLight` holds a persistent local Tuya connection to one
controller and exposes a small, protocol-neutral API:

  - ``poll()``                refresh state from the device
  - ``apply_command(cmd)``    apply an HA-JSON-schema-style command
  - ``state_dict()``          current state in HA JSON schema form
  - ``add_listener(cb)``      be notified on state/availability changes

Interfaces (MQTT, REST, ...) register as listeners and translate to/from their
own protocol. The light knows nothing about MQTT or HTTP.

DP (data point) schema for these controllers (standard Tuya light):
  20  on/off        bool
  21  work mode     enum  white | colour | scene | music
  22  brightness    int   ~10 .. 1000  (white-mode only; unused here)
  23  color temp    int   0 (warm) .. 1000 (cool)  (unused; no white channel)
  24  color (HSV)   str   12-hex  HHHHSSSSVVVV  (H 0-360, S 0-1000, V 0-1000)

These are RGB pixel strips with no white channel, so the bridge always drives
`colour` mode and carries brightness in the HSV value component.
"""

import logging
import threading
import time

import tinytuya

log = logging.getLogger("gemstone.device")

# Tuya DP indices.
DP_POWER = "20"
DP_MODE = "21"
DP_BRIGHT = "22"   # white-mode brightness; unused (these strips are RGB-only)
DP_COLOR = "24"

# Listener event kinds.
EVENT_STATE = "state"
EVENT_AVAILABILITY = "availability"


def clamp(value, low, high):
    return max(low, min(high, value))


def ha_brightness_to_v(ha_bri):
    """HA brightness 1..255 -> Tuya HSV value component 0..1000."""
    ha_bri = clamp(int(ha_bri), 1, 255)
    return clamp(int(round(ha_bri / 255 * 1000)), 0, 1000)


def v_to_ha_brightness(v):
    """Tuya HSV value component 0..1000 -> HA brightness 1..255."""
    v = clamp(int(v), 0, 1000)
    return clamp(int(round(v / 1000 * 254)) + 1, 1, 255)


def ha_to_tuya_color(h, s, ha_bri):
    """HA hue (0-360), sat (0-100) + brightness (1-255) -> Tuya 12-hex HSV.

    Brightness is encoded as the HSV value component, which is how these
    RGB-only controllers actually dim in `colour` mode.
    """
    h = clamp(int(round(h)), 0, 360)
    s_tuya = clamp(int(round(s * 10)), 0, 1000)   # 0-100 -> 0-1000
    v_tuya = ha_brightness_to_v(ha_bri)
    return f"{h:04x}{s_tuya:04x}{v_tuya:04x}"


def parse_tuya_hsv(hexstr):
    """Tuya 12-hex HSV -> (hue 0-360, sat 0-100, value 0-1000) or None."""
    if not hexstr or len(hexstr) < 12:
        return None
    try:
        h = int(hexstr[0:4], 16)
        s = int(hexstr[4:8], 16) / 10.0   # 0-1000 -> 0-100
        v = int(hexstr[8:12], 16)
        return (clamp(h, 0, 360), clamp(s, 0, 100), clamp(v, 0, 1000))
    except ValueError:
        return None


class GemstoneLight:
    """One Gemstone controller: persistent Tuya connection + state cache."""

    def __init__(self, slug, name, dev_id, local_key, ip, version=3.3):
        self.slug = slug
        self.name = name
        self.dev_id = dev_id
        self.ip = ip
        self.version = version

        self.lock = threading.Lock()
        self.available = False

        # Remember last color + brightness so partial commands (e.g. a
        # brightness-only change) can rebuild a full HSV color value.
        self.last_brightness = 255
        self.last_h = 0
        self.last_s = 0

        # Cache of the last known DP set. Status polls right after a command
        # sometimes echo only the changed DP, so we merge rather than replace -
        # otherwise a missing power DP would look like "off".
        self.dps = {}

        self._listeners = []
        self._listeners_lock = threading.Lock()

        self.dev = tinytuya.Device(dev_id, ip, local_key)
        self.dev.set_version(version)
        self.dev.set_socketPersistent(True)
        self.dev.set_socketTimeout(5)

    # -- Listener plumbing --------------------------------------------------

    def add_listener(self, callback):
        """Register ``callback(light, kind)`` for state/availability changes."""
        with self._listeners_lock:
            self._listeners.append(callback)

    def _notify(self, kind):
        with self._listeners_lock:
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(self, kind)
            except Exception:  # noqa: BLE001 - never let one listener break others
                log.exception("[%s] listener error (%s)", self.slug, kind)

    # -- State --------------------------------------------------------------

    def state_dict(self):
        """Current state in Home Assistant JSON light schema form."""
        return {
            "state": "ON" if self.dps.get(DP_POWER) else "OFF",
            "color_mode": "hs",
            "color": {"h": self.last_h, "s": self.last_s},
            "brightness": self.last_brightness,
        }

    def _refresh_cache_from_dps(self):
        """Update cached hue/sat/brightness from the color DP, if present."""
        hsv = parse_tuya_hsv(self.dps.get(DP_COLOR))
        if hsv:
            h, s, v = hsv
            self.last_h, self.last_s = h, s
            self.last_brightness = v_to_ha_brightness(v)

    def set_availability(self, online):
        if online == self.available:
            return
        self.available = online
        log.info("[%s] %s", self.slug, "online" if online else "offline")
        self._notify(EVENT_AVAILABILITY)

    # -- Tuya I/O -----------------------------------------------------------

    def _read_status(self):
        """Return the dps dict, or None on failure."""
        with self.lock:
            try:
                data = self.dev.status()
            except Exception as exc:  # noqa: BLE001 - tinytuya raises broadly
                log.debug("[%s] status() failed: %s", self.slug, exc)
                return None
        if not data or "dps" not in data:
            if data and data.get("Error"):
                log.debug("[%s] status error: %s", self.slug, data)
            return None
        return data["dps"]

    def poll(self):
        """Refresh state from the device and notify listeners."""
        dps = self._read_status()
        if dps is None:
            self.set_availability(False)
            return
        self.set_availability(True)
        self.dps.update(dps)
        self._refresh_cache_from_dps()
        self._notify(EVENT_STATE)

    def _write(self, values):
        """Write one or more DPs atomically; return True on success."""
        with self.lock:
            try:
                if len(values) == 1:
                    (idx, val), = values.items()
                    self.dev.set_value(idx, val, nowait=False)
                else:
                    self.dev.set_multiple_values(values, nowait=False)
                return True
            except Exception as exc:  # noqa: BLE001
                log.warning("[%s] write %s failed: %s", self.slug, values, exc)
                return False

    # -- Command handling ---------------------------------------------------

    def apply_command(self, cmd):
        """Apply an HA JSON-schema-style command dict.

        Recognised keys (all optional):
          state       "ON" / "OFF"
          brightness  1..255
          color       {"h": 0-360, "s": 0-100}

        A command carrying brightness or color is realised as a single atomic
        colour-mode write (power + mode + HSV), since brightness rides in the
        HSV value component on this hardware.

        A bare "ON" (no brightness/color) only writes the power DP, so the
        controller restores its own last brightness/color/mode instead of the
        bridge overwriting it with a cached value. "OFF" only writes power.
        """
        if not isinstance(cmd, dict):
            log.warning("[%s] ignoring non-dict command: %r", self.slug, cmd)
            return self.state_dict()

        if cmd.get("brightness") is not None:
            self.last_brightness = clamp(int(cmd["brightness"]), 1, 255)

        color = cmd.get("color")
        if isinstance(color, dict):
            self.last_h = clamp(int(round(color.get("h", self.last_h))), 0, 360)
            self.last_s = clamp(int(round(color.get("s", self.last_s))), 0, 100)

        state = cmd.get("state")
        if isinstance(state, str):
            state = state.upper()

        has_brightness = cmd.get("brightness") is not None
        has_color = isinstance(color, dict)

        writes = {}
        if state == "OFF":
            writes = {DP_POWER: False}
        elif has_brightness or has_color:
            # Explicit brightness/color: drive a full colour-mode write so the
            # requested level is applied (brightness rides in the HSV value).
            writes = {
                DP_POWER: True,
                DP_MODE: "colour",
                DP_COLOR: ha_to_tuya_color(
                    self.last_h, self.last_s, self.last_brightness
                ),
            }
        elif state == "ON":
            # Bare on/off: just power the controller on and let it restore its
            # own last brightness/color/mode. The bridge no longer overwrites
            # device state with a possibly-stale cached value; the reconcile
            # poll below (~0.6s later, not the full poll interval) syncs our
            # cache with whatever the controller actually restored.
            writes = {DP_POWER: True}

        if writes:
            log.debug("[%s] command %s -> %s", self.slug, cmd, writes)
            if self._write(writes):
                # Optimistically apply what we wrote so state is correct even
                # if the device's immediate status echo is partial.
                self.dps.update(writes)
            self._notify(EVENT_STATE)

        # Reconcile with the device shortly after.
        time.sleep(0.6)
        self.poll()
        return self.state_dict()
