"""Gemstone Lights -> Home Assistant / generic bridge.

A small self-hosted service that controls Gemstone Lights controllers locally
over the Tuya LAN protocol and exposes them through pluggable interfaces:

  - mqtt: Home Assistant MQTT discovery (native `light` entities, no YAML)
  - rest: a broker-free HTTP/JSON API + webhooks + a browser test page

The Tuya control core (``gemstone.device``) is interface-agnostic; interfaces
attach to each light as listeners and translate to/from their protocol.
"""

__version__ = "1.0.0"
