# Linking gemstonecontroller to Home Assistant

There are two ways to expose the controllers to Home Assistant. Pick one:

- **[Option A — MQTT discovery](#option-a--mqtt-discovery-recommended)** —
  recommended. Entities auto-create, no YAML. Requires an MQTT broker.
- **[Option B — REST](#option-b--rest-no-broker)** — no broker, but you write
  some YAML and it isn't auto-discovered.

Both assume the bridge is already running with the matching interface enabled
(`INTERFACES=mqtt`, `rest`, or `mqtt,rest`). Replace the example host
`bridge.local:8080` with wherever the bridge runs, and the slug `gemstone_back`
with your own (the slug is derived from each controller's name, e.g.
`Gemstone Back` → `gemstone_back`).

## Option A — MQTT discovery (recommended)

With `mqtt` enabled and Home Assistant pointed at the **same broker**, the
lights appear automatically. On connect the bridge publishes retained discovery
configs to `homeassistant/light/gemstone_<slug>/config`, so HA creates one
`light` entity per controller with **no YAML and no custom integration**. The
entities survive HA restarts (discovery is retained), and new controllers show
up on the next bridge start.

1. Add the **MQTT integration** in HA (*Settings → Devices & Services → Add
   Integration → MQTT*), pointed at the same broker the bridge uses, with
   discovery enabled and the prefix `homeassistant` (the default).
2. The entities appear as `light.gemstone_<slug>` — add them to a dashboard.

Each light exposes on/off, brightness, and RGB (`hs`) color. There's no
color-temperature control; see the README's hardware notes for why.

### Verify discovery is flowing

From a host that can reach the broker, confirm the bridge published the
discovery configs and live state:

```bash
# one retained config line per controller
mosquitto_sub -t 'homeassistant/light/gemstone_+/config' -v -W 3

# availability + state should report online + JSON
mosquitto_sub -t 'gemstone/+/availability' -t 'gemstone/+/state' -v -W 5
```

If you see nothing, check that HA and the bridge point at the **same** broker
and that discovery is enabled with prefix `homeassistant`.

## Option B — REST (no broker)

If you don't run MQTT, drive the bridge from HA via `rest_command` and a
`template` light. This is more YAML than MQTT and isn't auto-discovered, but it
needs no broker.

The example below wires up **one** controller (`gemstone_back`). **Repeat the
`rest_command`, `sensor`, and `template` light blocks for each controller**,
swapping the slug (`gemstone_back` → `gemstone_front`, etc.) and the friendly
name each time.

```yaml
rest_command:
  gemstone_back_set:
    url: "http://bridge.local:8080/api/lights/gemstone_back/set"
    method: POST
    content_type: "application/json"
    payload: "{{ payload }}"
    # If REST_TOKEN is set on the bridge, add:
    # headers:
    #   authorization: "Bearer YOUR_TOKEN"

sensor:
  - platform: rest
    name: gemstone_back_raw
    resource: "http://bridge.local:8080/api/lights/gemstone_back"
    value_template: "{{ value_json.state.state }}"
    json_attributes_path: "$.state"
    json_attributes: ["brightness", "color"]
    scan_interval: 30

template:
  - light:
      - name: "Gemstone Back"
        unique_id: gemstone_back_rest
        state: "{{ states('sensor.gemstone_back_raw') == 'ON' }}"
        level: "{{ state_attr('sensor.gemstone_back_raw','brightness') | int(255) }}"
        turn_on:
          service: rest_command.gemstone_back_set
          data:
            payload: >-
              {"state":"ON"
              {%- if brightness is defined %},"brightness":{{ brightness }}{% endif %}
              {%- if hs_color is defined %},"color":{"h":{{ hs_color[0]|round }},"s":{{ hs_color[1]|round }}}{% endif %}
              }
        turn_off:
          service: rest_command.gemstone_back_set
          data:
            payload: '{"state":"OFF"}'
        set_level:
          service: rest_command.gemstone_back_set
          data:
            payload: '{"state":"ON","brightness":{{ brightness }}}'
        set_color:
          service: rest_command.gemstone_back_set
          data:
            payload: '{"state":"ON","color":{"h":{{ h|round }},"s":{{ s|round }}}}'
```

### Verify the REST path

Before wiring up HA, confirm the bridge answers directly (add
`?token=YOUR_TOKEN` or a Bearer header if `REST_TOKEN` is set):

```bash
curl -s http://bridge.local:8080/api/lights
```

You can also open `http://bridge.local:8080/` in a browser for the built-in
test page. See the README's REST API section for the full endpoint list.
