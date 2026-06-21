"""Bridge orchestration: build devices, start interfaces, run the poll loop."""

import logging
import signal
import time

from .config import AppConfig, load_devices
from .device import GemstoneLight

log = logging.getLogger("gemstone")


class Bridge:
    def __init__(self, config=None):
        self.cfg = config or AppConfig()

        logging.basicConfig(
            level=getattr(logging, self.cfg.log_level, logging.INFO),
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )

        device_cfgs = load_devices()
        if not device_cfgs:
            raise SystemExit(
                "No controllers configured. Set at least GEMSTONE_DEVICE_1="
                "'Name|devId|localKey|ip' (see README)."
            )

        self.lights = [
            GemstoneLight(d.slug, d.name, d.dev_id, d.local_key, d.ip, d.version)
            for d in device_cfgs
        ]

        self.interfaces = self._build_interfaces()
        self.running = True

    def _build_interfaces(self):
        selected = self.cfg.enabled_interfaces()
        unknown = self.cfg.unknown_interfaces()
        if unknown:
            log.warning("Ignoring unknown INTERFACES: %s", ", ".join(sorted(unknown)))
        if not selected:
            raise SystemExit(
                "No valid interfaces enabled. Set INTERFACES to any of: "
                "mqtt, rest (comma-separated)."
            )

        interfaces = []
        if "mqtt" in selected:
            from .mqtt_interface import MqttInterface
            interfaces.append(MqttInterface(
                self.lights,
                host=self.cfg.mqtt_host,
                port=self.cfg.mqtt_port,
                username=self.cfg.mqtt_username,
                password=self.cfg.mqtt_password,
                discovery_prefix=self.cfg.mqtt_discovery_prefix,
                base_topic=self.cfg.mqtt_base_topic,
            ))
        if "rest" in selected:
            from .rest_interface import RestInterface
            interfaces.append(RestInterface(
                self.lights,
                host=self.cfg.rest_host,
                port=self.cfg.rest_port,
                token=self.cfg.rest_token,
            ))
        return interfaces

    # -- Polling loop -------------------------------------------------------

    def poll_loop(self):
        while self.running:
            for light in self.lights:
                if not self.running:
                    break
                light.poll()
            # Sleep in small slices so shutdown stays responsive.
            slept = 0.0
            while self.running and slept < self.cfg.poll_interval:
                time.sleep(0.5)
                slept += 0.5

    def stop(self, *_):
        if not self.running:
            return
        log.info("Shutting down...")
        self.running = False
        for iface in self.interfaces:
            try:
                iface.stop()
            except Exception:  # noqa: BLE001
                log.exception("Error stopping %s interface", getattr(iface, "name", "?"))

    def run(self):
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)

        log.info(
            "Starting Gemstone bridge: %d controller(s) [%s], interface(s): %s",
            len(self.lights),
            ", ".join(l.slug for l in self.lights),
            ", ".join(iface.name for iface in self.interfaces),
        )

        for iface in self.interfaces:
            iface.start()

        try:
            self.poll_loop()
        finally:
            self.stop()


def main():
    Bridge().run()
