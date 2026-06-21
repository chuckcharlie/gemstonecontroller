"""Broker-free HTTP/JSON interface + webhooks + browser test page.

This makes the bridge usable without an MQTT broker and beyond Home Assistant
(Node-RED, Homebridge, shell scripts, phone shortcuts, other dashboards).

Endpoints:
  GET  /                          minimal browser control page (test UI)
  GET  /api/lights                list all lights + current state
  GET  /api/lights/<slug>         one light's state
  POST /api/lights/<slug>/set     apply a command (JSON body, HA schema)
  GET|POST /webhook/<slug>        apply a command via query params or JSON

Command shape (all keys optional):
  {"state": "ON"|"OFF", "brightness": 1-255, "color": {"h": 0-360, "s": 0-100}}

Webhook query-param form (friendlier for simple callers):
  /webhook/<slug>?state=on&brightness=128&h=120&s=100

Security: if ``REST_TOKEN`` is set, every /api and /webhook request must carry
it as ``Authorization: Bearer <token>`` or ``?token=<token>``. If it is NOT
set, the interface is unauthenticated and binds 0.0.0.0 by default - only
expose it on a trusted LAN. A warning is logged at startup in that case.
"""

import logging
import threading

from flask import Flask, jsonify, request

log = logging.getLogger("gemstone.rest")


class RestInterface:
    name = "rest"

    def __init__(self, lights, *, host="0.0.0.0", port=8080, token=None):
        self.lights = {light.slug: light for light in lights}
        self.host = host
        self.port = port
        self.token = token

        self.app = Flask(__name__)
        # Quiet Flask's default request logging at INFO; rely on our logger.
        logging.getLogger("werkzeug").setLevel(logging.WARNING)
        self._register_routes()
        self._thread = None

    # -- Lifecycle ----------------------------------------------------------

    def start(self):
        if not self.token:
            log.warning(
                "REST interface has no REST_TOKEN set - API is UNAUTHENTICATED. "
                "Only expose %s:%s on a trusted network.", self.host, self.port,
            )
        self._thread = threading.Thread(
            target=self._serve, name="rest", daemon=True
        )
        self._thread.start()
        log.info("REST interface listening on http://%s:%s", self.host, self.port)

    def _serve(self):
        # Flask's built-in server is fine for a small home LAN service.
        self.app.run(
            host=self.host,
            port=self.port,
            threaded=True,
            use_reloader=False,
            debug=False,
        )

    def stop(self):
        # Served from a daemon thread; it tears down with the process.
        pass

    # -- Auth ---------------------------------------------------------------

    def _authorized(self):
        if not self.token:
            return True
        provided = None
        header = request.headers.get("Authorization", "")
        if header.startswith("Bearer "):
            provided = header[len("Bearer "):].strip()
        if not provided:
            provided = request.values.get("token")
        return provided == self.token

    # -- Helpers ------------------------------------------------------------

    def _light_json(self, light):
        return {
            "slug": light.slug,
            "name": light.name,
            "available": light.available,
            "state": light.state_dict(),
        }

    @staticmethod
    def _command_from_request():
        """Build a command dict from a JSON body and/or query/form params."""
        cmd = {}
        body = request.get_json(silent=True)
        if isinstance(body, dict):
            cmd.update(body)

        args = request.values  # merges query string + form fields
        if "state" in args:
            cmd["state"] = args.get("state")
        if "brightness" in args:
            try:
                cmd["brightness"] = int(args.get("brightness"))
            except (TypeError, ValueError):
                pass

        h = args.get("h")
        s = args.get("s")
        if h is not None or s is not None:
            color = cmd.get("color")
            if not isinstance(color, dict):
                color = {}
            try:
                if h is not None:
                    color["h"] = int(h)
                if s is not None:
                    color["s"] = int(s)
            except (TypeError, ValueError):
                pass
            if color:
                cmd["color"] = color
        return cmd

    # -- Routes -------------------------------------------------------------

    def _register_routes(self):
        app = self.app

        @app.before_request
        def _guard():
            # The test page itself is open; the data/command endpoints are
            # guarded when a token is configured.
            if request.path == "/" or request.path == "/healthz":
                return None
            if not self._authorized():
                return jsonify({"error": "unauthorized"}), 401
            return None

        @app.get("/healthz")
        def healthz():
            return jsonify({"status": "ok", "lights": list(self.lights)})

        @app.get("/api/lights")
        def list_lights():
            return jsonify([self._light_json(l) for l in self.lights.values()])

        @app.get("/api/lights/<slug>")
        def get_light(slug):
            light = self.lights.get(slug)
            if not light:
                return jsonify({"error": "unknown light"}), 404
            return jsonify(self._light_json(light))

        @app.post("/api/lights/<slug>/set")
        def set_light(slug):
            light = self.lights.get(slug)
            if not light:
                return jsonify({"error": "unknown light"}), 404
            cmd = self._command_from_request()
            light.apply_command(cmd)
            return jsonify(self._light_json(light))

        @app.route("/webhook/<slug>", methods=["GET", "POST"])
        def webhook(slug):
            light = self.lights.get(slug)
            if not light:
                return jsonify({"error": "unknown light"}), 404
            cmd = self._command_from_request()
            light.apply_command(cmd)
            return jsonify(self._light_json(light))

        @app.get("/")
        def index():
            return TEST_PAGE_HTML, 200, {"Content-Type": "text/html; charset=utf-8"}


# ---------------------------------------------------------------------------
# Minimal self-contained browser test page (vanilla JS, no build step).
# ---------------------------------------------------------------------------

TEST_PAGE_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Gemstone Control</title>
<style>
  :root { color-scheme: light dark; }
  body { font-family: system-ui, sans-serif; max-width: 640px; margin: 2rem auto;
         padding: 0 1rem; }
  h1 { font-size: 1.3rem; }
  .light { border: 1px solid #8884; border-radius: 10px; padding: 1rem;
           margin: 1rem 0; }
  .row { display: flex; align-items: center; gap: .75rem; flex-wrap: wrap;
         margin: .5rem 0; }
  .name { font-weight: 600; flex: 1; }
  .badge { font-size: .75rem; padding: .15rem .5rem; border-radius: 999px;
           background: #8883; }
  .badge.on { background: #2ecc7088; }
  .badge.off { background: #8883; }
  .badge.unavail { background: #e74c3c88; }
  button { padding: .4rem .8rem; border-radius: 8px; border: 1px solid #8886;
           background: #8881; cursor: pointer; }
  input[type=range] { flex: 1; }
  .muted { color: #8889; font-size: .85rem; }
  code { background: #8882; padding: .1rem .3rem; border-radius: 4px; }
</style>
</head>
<body>
  <h1>Gemstone Control</h1>
  <p class="muted">Test page for the REST interface. Changes apply directly to
     the controllers.</p>
  <div id="lights"></div>
  <p class="muted">API: <code>GET /api/lights</code>,
     <code>POST /api/lights/&lt;slug&gt;/set</code>.</p>

<script>
// If the API is token-protected, append ?token=... to this page URL and we
// forward it on every request.
const TOKEN = new URLSearchParams(location.search).get("token");
function headers() {
  const h = {"Content-Type": "application/json"};
  if (TOKEN) h["Authorization"] = "Bearer " + TOKEN;
  return h;
}
function qs() { return TOKEN ? ("?token=" + encodeURIComponent(TOKEN)) : ""; }

// Convert an #rrggbb hex color to HA hue (0-360) + saturation (0-100).
function hexToHS(hex) {
  const r = parseInt(hex.slice(1,3),16)/255;
  const g = parseInt(hex.slice(3,5),16)/255;
  const b = parseInt(hex.slice(5,7),16)/255;
  const max = Math.max(r,g,b), min = Math.min(r,g,b), d = max-min;
  let h = 0;
  if (d !== 0) {
    if (max === r) h = ((g-b)/d) % 6;
    else if (max === g) h = (b-r)/d + 2;
    else h = (r-g)/d + 4;
    h *= 60; if (h < 0) h += 360;
  }
  const s = max === 0 ? 0 : d/max;
  return {h: Math.round(h), s: Math.round(s*100)};
}

async function send(slug, cmd) {
  await fetch("/api/lights/" + slug + "/set" + qs(),
    {method: "POST", headers: headers(), body: JSON.stringify(cmd)});
  await refresh();
}

async function refresh() {
  let data;
  try {
    const res = await fetch("/api/lights" + qs(), {headers: headers()});
    data = await res.json();
  } catch (e) { return; }
  const root = document.getElementById("lights");
  root.innerHTML = "";
  for (const l of data) {
    const st = l.state || {};
    const on = st.state === "ON";
    const div = document.createElement("div");
    div.className = "light";
    const badge = !l.available ? '<span class="badge unavail">unavailable</span>'
      : (on ? '<span class="badge on">on</span>' : '<span class="badge off">off</span>');
    div.innerHTML = `
      <div class="row">
        <span class="name">${l.name}</span>${badge}
      </div>
      <div class="row">
        <button data-act="on">On</button>
        <button data-act="off">Off</button>
        <input type="color" data-act="color" value="#ffffff">
      </div>
      <div class="row">
        <span class="muted">Brightness</span>
        <input type="range" min="1" max="255" value="${st.brightness || 255}"
               data-act="bri">
      </div>
      <div class="row muted">slug: <code>${l.slug}</code></div>`;
    div.querySelector('[data-act=on]').onclick = () => send(l.slug, {state:"ON"});
    div.querySelector('[data-act=off]').onclick = () => send(l.slug, {state:"OFF"});
    div.querySelector('[data-act=color]').onchange = (e) =>
      send(l.slug, {state:"ON", color: hexToHS(e.target.value)});
    div.querySelector('[data-act=bri]').onchange = (e) =>
      send(l.slug, {state:"ON", brightness: parseInt(e.target.value,10)});
    root.appendChild(div);
  }
}

refresh();
setInterval(refresh, 5000);
</script>
</body>
</html>
"""
