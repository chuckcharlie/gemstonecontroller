"""Home Assistant MQTT discovery interface.

Publishes a retained discovery config per controller so HA auto-creates native
`light` entities (no YAML, no custom integration). Subscribes to each light's
command topic, and mirrors state/availability back as the lights change.

Topic layout (with defaults ``MQTT_BASE_TOPIC=gemstone``,
``MQTT_DISCOVERY_PREFIX=homeassistant``):

  homeassistant/light/gemstone_<slug>/config   discovery (retained)
  gemstone/<slug>/set                          commands in (HA JSON schema)
  gemstone/<slug>/state                        state out (retained)
  gemstone/<slug>/availability                 online/offline (retained, LWT)
"""

import json
import logging
import threading
import time

import paho.mqtt.client as mqtt

from .device import EVENT_AVAILABILITY, EVENT_STATE

log = logging.getLogger("gemstone.mqtt")


class MqttInterface:
    name = "mqtt"

    def __init__(self, lights, *, host, port, username=None, password=None,
                 discovery_prefix="homeassistant", base_topic="gemstone"):
        self.lights = list(lights)
        self.host = host
        self.port = port
        self.discovery_prefix = discovery_prefix
        self.base_topic = base_topic

        self._stopping = False
        self._command_topics = {}  # topic -> light

        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"{base_topic}-bridge",
        )
        if username:
            self.client.username_pw_set(username, password)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message

        for light in self.lights:
            self._command_topics[self._t_command(light)] = light
            # LWT marks the light unavailable if the bridge dies unexpectedly.
            self.client.will_set(
                self._t_availability(light), "offline", qos=1, retain=True
            )
            light.add_listener(self._on_light_event)

    # -- Topic helpers ------------------------------------------------------

    def _t_command(self, light):
        return f"{self.base_topic}/{light.slug}/set"

    def _t_state(self, light):
        return f"{self.base_topic}/{light.slug}/state"

    def _t_availability(self, light):
        return f"{self.base_topic}/{light.slug}/availability"

    def _discovery_topic(self, light):
        return f"{self.discovery_prefix}/light/{self.base_topic}_{light.slug}/config"

    # -- Lifecycle ----------------------------------------------------------

    def start(self):
        self._connect_with_retry()
        self.client.loop_start()

    def stop(self):
        self._stopping = True
        for light in self.lights:
            # Best-effort explicit offline (in addition to the LWT).
            try:
                self.client.publish(
                    self._t_availability(light), "offline", qos=1, retain=True
                )
            except Exception:  # noqa: BLE001
                pass
        try:
            self.client.loop_stop()
            self.client.disconnect()
        except Exception:  # noqa: BLE001
            pass

    def _connect_with_retry(self):
        while not self._stopping:
            try:
                self.client.connect(self.host, self.port, keepalive=60)
                return
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "MQTT connect to %s:%s failed (%s); retrying in 5s",
                    self.host, self.port, exc,
                )
                time.sleep(5)

    # -- MQTT callbacks -----------------------------------------------------

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code != 0:
            log.error("MQTT connect failed: %s", reason_code)
            return
        log.info("Connected to MQTT %s:%s", self.host, self.port)
        for light in self.lights:
            self._publish_discovery(light)
            client.subscribe(self._t_command(light), qos=1)
            log.info("[%s] subscribed %s", light.slug, self._t_command(light))
            # Seed retained availability/state for whatever we know so far.
            self._publish_availability(light)
            if light.available:
                self._publish_state(light)

    def _on_message(self, client, userdata, msg):
        light = self._command_topics.get(msg.topic)
        if not light:
            return
        payload = msg.payload.decode("utf-8", errors="replace")
        try:
            cmd = json.loads(payload)
        except (ValueError, TypeError):
            log.warning("[%s] bad command payload: %r", light.slug, payload)
            return
        # Run command handling off the MQTT loop thread so a slow Tuya write
        # never stalls the network loop.
        threading.Thread(
            target=light.apply_command, args=(cmd,), daemon=True
        ).start()

    # -- Listener -----------------------------------------------------------

    def _on_light_event(self, light, kind):
        if kind == EVENT_AVAILABILITY:
            self._publish_availability(light)
        elif kind == EVENT_STATE:
            self._publish_state(light)

    # -- Publishing ---------------------------------------------------------

    def _publish_discovery(self, light):
        config = {
            "schema": "json",
            "name": light.name,
            "unique_id": f"{self.base_topic}_{light.slug}",
            "command_topic": self._t_command(light),
            "state_topic": self._t_state(light),
            "availability_topic": self._t_availability(light),
            "payload_available": "online",
            "payload_not_available": "offline",
            "brightness": True,
            "brightness_scale": 255,
            "color_mode": True,
            # RGB-only strips: expose hs color only. color_temp/white mode
            # reports on but produces no visible light on this hardware.
            "supported_color_modes": ["hs"],
            "device": {
                "identifiers": [f"gemstone_{light.dev_id}"],
                "name": light.name,
                "manufacturer": "Gemstone Lights",
                "model": "Tuya local",
            },
        }
        self.client.publish(
            self._discovery_topic(light), json.dumps(config), qos=1, retain=True
        )
        log.info("[%s] published discovery -> %s", light.slug, self._discovery_topic(light))

    def _publish_state(self, light):
        self.client.publish(
            self._t_state(light), json.dumps(light.state_dict()), qos=1, retain=True
        )
        log.debug("[%s] state -> %s", light.slug, light.state_dict())

    def _publish_availability(self, light):
        self.client.publish(
            self._t_availability(light),
            "online" if light.available else "offline",
            qos=1,
            retain=True,
        )
