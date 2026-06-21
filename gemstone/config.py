"""Configuration loading from environment variables.

Everything is configured via env vars so nothing device-specific or secret is
baked into the image. The example ``docker-compose.yml`` sets these directly in
the service's ``environment:`` block; an ``.env`` file is an equivalent option.

Controllers are declared one variable per device (so adding an Nth controller
is one line), using a delimited field format:

    GEMSTONE_DEVICE_1=Name|devId|localKey|ip[|tuya_version]
    GEMSTONE_DEVICE_2=...

Any variable whose name starts with ``GEMSTONE_DEVICE_`` is treated as a device
declaration; they are processed in sorted name order. The default field
delimiter is ``|`` (override with ``GEMSTONE_FIELD_DELIMITER`` if a localKey
ever contains one).
"""

import logging
import os

log = logging.getLogger("gemstone.config")

# Default local Tuya protocol version for these controllers.
DEFAULT_TUYA_VERSION = 3.3

DEVICE_PREFIX = "GEMSTONE_DEVICE_"


def slugify(name):
    """Turn a friendly name into a stable topic/url-safe slug.

    "Gemstone Back" -> "gemstone_back"
    """
    out = []
    for ch in name.strip().lower():
        if ch.isalnum():
            out.append(ch)
        elif ch in (" ", "-", "_", "."):
            out.append("_")
        # everything else is dropped
    slug = "".join(out).strip("_")
    while "__" in slug:
        slug = slug.replace("__", "_")
    return slug or "light"


class DeviceConfig:
    """A single controller's connection details."""

    def __init__(self, name, dev_id, local_key, ip, version):
        self.name = name
        self.dev_id = dev_id
        self.local_key = local_key
        self.ip = ip
        self.version = version
        self.slug = slugify(name)

    def __repr__(self):
        # Never include the local key in logs/repr.
        return (
            f"DeviceConfig(slug={self.slug!r}, name={self.name!r}, "
            f"dev_id={self.dev_id!r}, ip={self.ip!r}, version={self.version})"
        )


def _parse_device(raw, delimiter):
    """Parse one ``Name|devId|localKey|ip[|version]`` string.

    Returns ``(DeviceConfig, None)`` on success or ``(None, error_message)``.
    """
    parts = [p.strip() for p in raw.split(delimiter)]
    if len(parts) < 4:
        return None, (
            "expected 'Name|devId|localKey|ip[|tuya_version]' "
            f"(got {len(parts)} field(s))"
        )

    name, dev_id, local_key, ip = parts[0], parts[1], parts[2], parts[3]
    if not (name and dev_id and local_key and ip):
        return None, "name, devId, localKey and ip must all be non-empty"

    version = DEFAULT_TUYA_VERSION
    if len(parts) >= 5 and parts[4]:
        try:
            version = float(parts[4])
        except ValueError:
            return None, f"invalid tuya_version {parts[4]!r} (expected e.g. 3.3)"

    return DeviceConfig(name, dev_id, local_key, ip, version), None


def load_devices(environ=None):
    """Build a list of :class:`DeviceConfig` from the environment.

    Invalid declarations are logged and skipped rather than aborting the whole
    bridge, so one typo doesn't take every controller offline. Slugs are made
    unique by suffixing duplicates.
    """
    environ = os.environ if environ is None else environ
    delimiter = environ.get("GEMSTONE_FIELD_DELIMITER", "|")

    keys = sorted(k for k in environ if k.startswith(DEVICE_PREFIX))
    devices = []
    slug_counts = {}

    for key in keys:
        raw = (environ.get(key) or "").strip()
        if not raw:
            continue
        device, err = _parse_device(raw, delimiter)
        if err:
            log.error("%s: %s", key, err)
            continue

        # Ensure slugs are unique even if two devices share a name.
        base = device.slug
        count = slug_counts.get(base, 0) + 1
        slug_counts[base] = count
        if count > 1:
            device.slug = f"{base}_{count}"

        devices.append(device)
        log.info("Configured device %r", device)

    return devices


def _env_float(environ, key, default):
    try:
        return float(environ.get(key, default))
    except (TypeError, ValueError):
        log.warning("Invalid %s=%r; using default %s", key, environ.get(key), default)
        return float(default)


def _env_int(environ, key, default):
    try:
        return int(environ.get(key, default))
    except (TypeError, ValueError):
        log.warning("Invalid %s=%r; using default %s", key, environ.get(key), default)
        return int(default)


class AppConfig:
    """Top-level runtime config (interfaces, MQTT, REST, polling)."""

    VALID_INTERFACES = {"mqtt", "rest"}

    def __init__(self, environ=None):
        environ = os.environ if environ is None else environ

        self.log_level = environ.get("LOG_LEVEL", "INFO").upper()
        self.poll_interval = _env_float(environ, "POLL_INTERVAL", 30)

        raw_interfaces = environ.get("INTERFACES", "mqtt")
        self.interfaces = {
            s.strip().lower() for s in raw_interfaces.split(",") if s.strip()
        }

        # MQTT
        self.mqtt_host = environ.get("MQTT_HOST", "mosquitto")
        self.mqtt_port = _env_int(environ, "MQTT_PORT", 1883)
        self.mqtt_username = environ.get("MQTT_USERNAME") or None
        self.mqtt_password = environ.get("MQTT_PASSWORD") or None
        self.mqtt_discovery_prefix = environ.get("MQTT_DISCOVERY_PREFIX", "homeassistant")
        self.mqtt_base_topic = environ.get("MQTT_BASE_TOPIC", "gemstone")

        # REST
        self.rest_host = environ.get("REST_HOST", "0.0.0.0")
        self.rest_port = _env_int(environ, "REST_PORT", 8080)
        self.rest_token = environ.get("REST_TOKEN") or None

    def unknown_interfaces(self):
        return self.interfaces - self.VALID_INTERFACES

    def enabled_interfaces(self):
        return self.interfaces & self.VALID_INTERFACES
