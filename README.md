# gemstonecontroller — Gemstone Lights local bridge

[![Docker Hub](https://img.shields.io/docker/pulls/chuckcharlie/gemstonecontroller?logo=docker)](https://hub.docker.com/r/chuckcharlie/gemstonecontroller)

Docker image: [`chuckcharlie/gemstonecontroller`](https://hub.docker.com/r/chuckcharlie/gemstonecontroller)

A small self-hosted container that controls **Gemstone Lights** controllers
locally over the **Tuya LAN protocol** (no cloud, no vendor app) and exposes
them through pluggable interfaces:

- **`mqtt`** — Home Assistant **MQTT discovery**: native `light` entities, no
  YAML, no custom integration.
- **`rest`** — a broker-free **HTTP/JSON API + webhooks + a browser test page**,
  usable from Home Assistant, Node-RED, Homebridge, shell scripts, phone
  shortcuts, or anything that speaks HTTP.

Enable either or both with one environment variable. It supports **any number
of controllers** — add one line per controller.

```
                         ┌─────────► MQTT broker ─────► Home Assistant (auto-discovered light)
controllers ◄── Tuya ──┤
   (TCP 6668, LAN)       └─────────► HTTP API / webhooks / test page ─► anything
```

## What this does and doesn't do

This is a **local control bridge**, not a replacement for the Gemstone app. It
gives you reliable, cloud-free control of the basics:

- **Works:** whole-controller on/off, brightness, and a single solid RGB color.
- **Doesn't work:** the custom themes, animations, per-zone/per-pixel patterns,
  schedules, and effects from the vendor app. Those are cloud/app managed and
  aren't exposed over the local Tuya protocol.
- **No color temperature:** these are RGB strips with no white channel, so
  white/color-temp mode produces no visible light (for "full on" use white
  `[255,255,255]` at full brightness).

Use this for automation and integration (Home Assistant, scripts, etc.) where
you want on/off, dimming, and color. Keep the vendor app around if you rely on
its animated themes. See [Hardware notes](#hardware-notes) for the details.

## What you need before starting

This bridge does **not** discover anything. You must already know, for **each**
controller:

| Value | What it is | How to get it |
|---|---|---|
| `devId` | Tuya device id (e.g. `ebxxxxxxxxxxxxxxxxxxxx`) | Frida extraction — see [`gemstone-localkey-extraction.md`](./gemstone-localkey-extraction.md) |
| `localKey` | per-device LAN encryption key (**secret**) | same extraction doc |
| LAN IP | the controller's address | your router / DHCP — pin it with a **DHCP reservation** |

The `localKey` only changes if a controller is re-paired or factory-reset, so
extraction is a one-time task.

> **Keep `localKey`s secret.** They are LAN encryption keys. Don't commit them.
> Put them in your `docker-compose.yml` (private) or an `.env` file that you
> keep out of version control.

## Configure controllers

Controllers are declared **one environment variable per controller**, so adding
the next one is a single line. The format is delimited fields:

```
GEMSTONE_DEVICE_<N> = Name|devId|localKey|ip[|tuya_version]
```

- `Name` is free text. The HA entity and REST slug are derived from it
  (`Gemstone Back` → `gemstone_back`).
- `tuya_version` is optional and defaults to `3.3`.
- Any variable starting with `GEMSTONE_DEVICE_` is picked up, in sorted order.
- If a `localKey` ever contains a `|`, set `GEMSTONE_FIELD_DELIMITER` to another
  character and use that in your declarations.

Example (three controllers):

```yaml
GEMSTONE_DEVICE_1: "Gemstone Back|ebxxxxxxxxxxxxxxxxxx01|xxxxxxxxxxxxxxxx|192.168.1.50"
GEMSTONE_DEVICE_2: "Gemstone Front|ebxxxxxxxxxxxxxxxxxx02|yyyyyyyyyyyyyyyy|192.168.1.51"
GEMSTONE_DEVICE_3: "Gemstone Garage|ebxxxxxxxxxxxxxxxxxx03|zzzzzzzzzzzzzzzz|192.168.1.52"
```

## Quick start

1. Copy [`docker-compose.yml`](./docker-compose.yml) and fill in your
   controllers + broker (or move values into `.env`, see
   [`.env.example`](./.env.example)).
2. Pull and start:

   ```bash
   docker compose up -d
   docker compose logs -f
   ```

   The compose file pulls the published image
   [`chuckcharlie/gemstonecontroller`](https://hub.docker.com/r/chuckcharlie/gemstonecontroller).
   To build locally instead, switch `image:` for `build: .` in the compose file
   and run `docker compose up -d --build`.

A healthy start logs the controller list, your enabled interfaces,
`Connected to MQTT ...` (if `mqtt`), `REST interface listening on ...` (if
`rest`), and `online` per controller once the first status poll decrypts.

## Configuration reference

| Variable | Default | Purpose |
|---|---|---|
| `INTERFACES` | `mqtt` | Which interfaces to run: `mqtt`, `rest`, or `mqtt,rest` |
| `GEMSTONE_DEVICE_<N>` | — (≥1 required) | A controller: `Name\|devId\|localKey\|ip[\|version]` |
| `GEMSTONE_FIELD_DELIMITER` | `\|` | Field delimiter for device declarations |
| `POLL_INTERVAL` | `30` | Seconds between state polls |
| `LOG_LEVEL` | `INFO` | `DEBUG` for verbose Tuya/MQTT logs |
| `MQTT_HOST` | `mosquitto` | MQTT broker host (use the broker HA uses) |
| `MQTT_PORT` | `1883` | MQTT broker port |
| `MQTT_USERNAME` / `MQTT_PASSWORD` | empty | MQTT auth (if your broker requires it) |
| `MQTT_DISCOVERY_PREFIX` | `homeassistant` | HA discovery prefix |
| `MQTT_BASE_TOPIC` | `gemstone` | Base topic for command/state/availability |
| `REST_HOST` | `0.0.0.0` | REST bind address |
| `REST_PORT` | `8080` | REST port (publish it in compose) |
| `REST_TOKEN` | empty | If set, `/api` and `/webhook` require this token |

## Using it with Home Assistant

Two ways to expose the controllers to HA, covered in detail in
**[HOME_ASSISTANT.md](./HOME_ASSISTANT.md)**:

- **MQTT discovery (recommended):** with `mqtt` enabled and HA on the **same
  broker**, the bridge publishes retained discovery configs and HA auto-creates
  one `light.gemstone_<slug>` entity per controller — no YAML, no custom
  integration. New controllers appear on the next bridge start.
- **REST (no broker):** with `rest` enabled, wire the lights up in HA with
  `rest_command` + a `template` light. More YAML and not auto-discovered, but
  needs no broker.

Each light exposes on/off, brightness, and RGB (`hs`) color. See
[Hardware notes](#hardware-notes) for why there's no color-temperature control.
The full step-by-step for both options (including verification commands) lives
in [HOME_ASSISTANT.md](./HOME_ASSISTANT.md).

## REST API

All endpoints accept/return JSON. If `REST_TOKEN` is set, send it as
`Authorization: Bearer <token>` or `?token=<token>` (the browser test page
forwards a `?token=` from its own URL).

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` | Browser test page (control all lights) |
| `GET` | `/healthz` | Liveness + configured slugs |
| `GET` | `/api/lights` | List all lights + state |
| `GET` | `/api/lights/<slug>` | One light's state |
| `POST` | `/api/lights/<slug>/set` | Apply a command (JSON body) |
| `GET`/`POST` | `/webhook/<slug>` | Apply a command via query params or JSON |

Command shape (all keys optional):

```json
{"state": "ON", "brightness": 200, "color": {"h": 120, "s": 100}}
```

Examples:

```bash
# Turn on, warm-ish color, mid brightness
curl -X POST http://bridge.local:8080/api/lights/gemstone_back/set \
  -H 'Content-Type: application/json' \
  -d '{"state":"ON","brightness":180,"color":{"h":30,"s":80}}'

# Webhook style (query params) — handy for simple callers
curl "http://bridge.local:8080/webhook/gemstone_back?state=on&brightness=128&h=240&s=100"

# Off
curl -X POST http://bridge.local:8080/api/lights/gemstone_back/set -d '{"state":"OFF"}'
```

### Browser test page

Open `http://<bridge-host>:8080/` for a minimal control UI (on/off, brightness
slider, color picker) that polls state every few seconds. Handy for verifying
control before wiring up HA. If `REST_TOKEN` is set, open
`http://<bridge-host>:8080/?token=YOUR_TOKEN`.

## Security note

The REST interface binds `0.0.0.0` and is **unauthenticated unless you set
`REST_TOKEN`**. It can turn your lights on and off, so:

- Only expose `REST_PORT` on a trusted LAN, **or**
- Set a long random `REST_TOKEN` (and put a reverse proxy / TLS in front if you
  expose it more widely).

The bridge logs a warning at startup when `rest` is enabled without a token.

## Hardware notes

These are **RGB pixel strips with no white channel**. The bridge always drives
the controller in Tuya `colour` mode and exposes **only `hs` color + brightness**
(no color temperature — white/color-temp mode reports "on" but produces no
visible light on this hardware). For plain "full on", set the color to white
(`rgb_color: [255,255,255]`) at full brightness. Brightness rides in the HSV
**value** component, which is how these strips actually dim.

The animated per-zone/per-pixel patterns from the vendor app are cloud/app
managed and are **not** controllable over local Tuya — you get whole-controller
on/off, a single solid color, and brightness.

### Tuya DP mapping

| DP | Meaning | Used |
|---|---|---|
| `20` | on/off (bool) | `state` ON/OFF |
| `21` | work mode | forced to `colour` on every "on" |
| `22` | white-mode brightness | unused (no white channel) |
| `23` | color temp | unused (no white channel) |
| `24` | color HSV (12-hex `HHHHSSSSVVVV`) | `hs` color **+** brightness (V) |

## Troubleshooting

- **Light shows "unavailable" / never logs `online`:** the bridge can't reach
  the controller on TCP 6668. Check the IP (DHCP reservation), VLAN/subnet
  routing from the Docker host, and firewall. Verify from the host:
  ```bash
  nc -vz <CONTROLLER_IP> 6668
  ```
- **Connects but state never decrypts:** wrong `localKey`/`devId`, or the key
  rotated after a re-pair/factory-reset. Re-extract per the extraction doc. If
  your controller uses a different protocol version, append it as the 5th field
  (e.g. `...|192.168.1.50|3.4`).
- **Lights don't appear in HA (MQTT):** confirm HA uses the **same** broker with
  discovery enabled and prefix `homeassistant`. Check the bridge published:
  ```bash
  mosquitto_sub -t 'homeassistant/light/gemstone_+/config' -v -W 3
  ```
- **REST returns 401:** `REST_TOKEN` is set; include it as a Bearer header or
  `?token=`.
- **More detail:** set `LOG_LEVEL=DEBUG` to see parsed commands and DP writes.

## How it works

The Tuya control core (`gemstone/device.py`) is interface-agnostic: it holds a
persistent local Tuya connection per controller, caches state, and notifies
listeners on change. Interfaces (`gemstone/mqtt_interface.py`,
`gemstone/rest_interface.py`) attach as listeners and translate to/from their
protocol. Adding another interface later is just another listener — the device
layer doesn't change.
