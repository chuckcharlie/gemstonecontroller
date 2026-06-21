# Changelog

## v1.0.0

- Initial release of **gemstonecontroller**, a self-hosted bridge that controls
  Gemstone Lights controllers locally over the Tuya LAN protocol (no cloud, no
  vendor app).
- **MQTT interface** (`mqtt`): Home Assistant MQTT discovery publishes a native
  `light` entity per controller — no YAML, no custom integration.
- **REST interface** (`rest`): broker-free HTTP/JSON API, webhooks, and a
  browser test page for use from Home Assistant, Node-RED, Homebridge, scripts,
  or anything that speaks HTTP. Optional bearer-token auth via `REST_TOKEN`.
- Enable either or both interfaces with the `INTERFACES` environment variable.
- Supports any number of controllers, declared one environment variable per
  controller (`GEMSTONE_DEVICE_<N>`).
- Per-controller on/off, brightness, and RGB (`hs`) color via Tuya DP `24`.
- Multi-arch (arm64/amd64) Docker image published to
  [`chuckcharlie/gemstonecontroller`](https://hub.docker.com/r/chuckcharlie/gemstonecontroller).
