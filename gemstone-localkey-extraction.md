# Gemstone Lights — extracting the local Tuya keys (devId + localKey)

A reproducible guide to pulling each **Gemstone Lights** controller's `devId` + `localKey` so they can be controlled locally (no cloud).

> **Scope:** this doc covers key extraction only — getting each controller's `devId` + `localKey`. What you do with them afterward (LocalTuya, a local bridge, etc.) is out of scope.

## What you need

- The Gemstone app account you log in with (so the device list, which carries the keys, syncs down).
- A Mac (or PC) with [Android Studio](https://developer.android.com/studio).
- The LAN IP of each controller (from your router/UniFi client list — these are Tuya-vendor clients on port 6668). This guide assumes you already have them.

## How it works

Gemstone controllers run on Tuya's white-label cloud but also speak the **local Tuya protocol (v3.3) on port 6668**. With each controller's `devId` + `localKey` you can control them entirely on the LAN.

The keys live in the app's encrypted local store and aren't exposed by ordinary proxy sniffing, so the reliable way to get them is to read them straight out of the **running app's memory with Frida**. That's the method below — it works and is app-agnostic across Tuya white-label apps.

> **Note:** the `localKey` only changes if a controller is re-paired or factory-reset. Otherwise it's permanent, so this is a one-time extraction.

---

## Step 1 — Create a rootable Android emulator

Install [Android Studio](https://developer.android.com/studio) first — it provides the emulator, the SDK, and `adb`.

Check your Mac chip (Apple menu → About This Mac): Apple M-series → `arm64` images; Intel → `x86_64`.

Then add `adb` to your PATH (the `platform-tools` dir only exists after Android Studio's SDK is installed; zsh is the macOS default):

```bash
echo 'export PATH="$HOME/Library/Android/sdk/platform-tools:$PATH"' >> ~/.zshrc
source ~/.zshrc
adb version   # confirm it prints a version
```

In Android Studio, open **Device Manager → `+` → Create Virtual Device**:

1. Pick a phone (e.g. **Pixel 8**).
2. **Pick the system image — the one choice that matters:** set **Services** to **Google APIs** (NOT "Google Play"). Google APIs allows root via `adb root`; the Play image blocks it. Choose the **standard** "Google APIs ARM 64 v8a" (Apple Silicon) or "x86_64" (Intel) image — not the "16 KB Page Size" variant. Any recent API level is fine (API 34 / Android 14 is well-tested).
3. Finish the wizard, then **launch the AVD**: in Device Manager, click the **▶ (Play)** button next to it and wait for it to fully boot to the Android home screen (the first boot can take a few minutes). The emulator must be running for every step that follows.

Confirm root:

```bash
adb devices         # lists e.g. "emulator-5554   device"
adb root            # prints "restarting adbd as root"
```

> **Heads-up:** if `adb root` says "adbd cannot run as root in production builds", you picked a Google Play image. Delete the AVD and recreate it with a Google APIs image.

---

## Step 2 — Install the Gemstone app

Download the app from APKPure (APKMirror didn't list it). You'll get a `.apk` or a `.xapk` (a bundle of split APKs) — both are handled below.

Plain `.apk`:

```bash
adb install ~/Downloads/your-gemstone.apk
```

`.xapk` (a zip of a base APK + split APKs):

```bash
cp ~/Downloads/your-gemstone.xapk ~/Downloads/gem.zip
cd ~/Downloads && unzip gem.zip -d gem-xapk && cd gem-xapk
adb install-multiple *.apk
```

---

## Step 3 — Log in so the device list syncs

1. Open Gemstone in the emulator and **log in with your account**.
2. Wait until your lights appear in the app. This pulls the device list — with the keys — from the cloud onto the device. (No pairing, no touching the physical lights.)

---

## Step 4 — Install Frida (pin to 16.x)

Frida 17 removed the global `Java` bridge the dump script relies on, so pin to 16.x:

```bash
pip3 install --user "frida==16.7.19" "frida-tools==13.7.1"
frida --version    # should print 16.7.19
```

Download the matching `frida-server-16.7.19-android-arm64.xz` (or `-x86_64` on Intel) from the [Frida releases](https://github.com/frida/frida/releases), push it to the emulator, and run it:

```bash
adb root
unxz frida-server-16.7.19-android-arm64.xz
adb push frida-server-16.7.19-android-arm64 /data/local/tmp/frida-server
adb shell "chmod 755 /data/local/tmp/frida-server"
# run it in its OWN terminal, foreground (leave it running):
adb shell /data/local/tmp/frida-server -l 0.0.0.0
```

In a second terminal, confirm Frida sees the app and note its process name:

```bash
frida-ps -U | grep -i gemstone
```

---

## Step 5 — Dump the keys

Save this as `dump_devices.js`. It reads `devId` + `localKey` straight out of the SDK's in-memory `DeviceBean` objects:

```javascript
Java.perform(function () {
  function safe(fn){ try { var v=fn(); return v===null?null:(""+v); } catch(e){ return null; } }
  var seen = {};
  Java.choose("com.thingclips.smart.sdk.bean.DeviceBean", {
    onMatch: function (inst) {
      var id = safe(function(){ return inst.getDevId(); });
      if (!id || seen[id]) return; seen[id] = true;
      send("DEVICE " + JSON.stringify({
        name:      safe(function(){ return inst.getName(); }),
        devId:     id,
        localKey:  safe(function(){ return inst.getLocalKey(); }),
        productId: safe(function(){ return inst.getProductId(); })
      }));
    },
    onComplete: function () { send("DONE unique=" + Object.keys(seen).length); }
  });
});
```

Save this as `run.py` (a one-shot runner — more reliable than the REPL):

```python
import sys, time, frida
src = open(sys.argv[1]).read()
session = frida.get_usb_device(timeout=10).attach("<APP_PROCESS_NAME>")  # from frida-ps
script = session.create_script(src)
script.on("message", lambda m, d: print(m.get("payload") or m.get("stack"), flush=True))
script.load()
time.sleep(float(sys.argv[2]) if len(sys.argv) > 2 else 8)
session.detach()
```

Run it:

```bash
python3 run.py dump_devices.js 10
```

You get one `DEVICE {...}` line per controller, each with its `devId` and `localKey`. That's everything you need.

> **Empty result?** If you see `DONE unique=0`, the device list hasn't synced yet — open the app, wait for the lights to show, and re-run.

> **Keep the keys secret.** The `localKey` is the per-device LAN encryption key. Store it in an env file or secrets manager, and single-quote it in shells (keys often contain characters like `! # ~ ( )`).

---

## Step 6 — Verify a key

Confirm a `devId` + `localKey` + IP triple decrypts, from any host that can reach the controller on TCP 6668:

```bash
python3 - <<'PY'
import tinytuya
d = tinytuya.Device("<DEVID>", "<CONTROLLER_IP>", "<LOCALKEY>")
d.set_version(3.3)
print(d.status())   # a dict with "dps" means the key is correct
PY
```

A clean `dps` response (e.g. `{"20": true, "21": "colour", ...}`) confirms it. A wrong key fails to decrypt.

---

## Step 7 — Clean up

- Stop frida-server: `adb shell "killall frida-server 2>/dev/null"`.
- Delete the APK/xapk files and the AVD (Device Manager → delete).

With the `devId` + `localKey` for each controller in hand, you can now control the lights locally however you like.

---

## Appendix — Tuya DP (data point) schema

Once you can talk to a controller, these are the data points it exposes:

| DP | Meaning | Type | Values / range |
| --- | --- | --- | --- |
| `20` | on/off | bool | `true` / `false` |
| `21` | work mode | enum | `white`, `colour`, `scene`, `music` |
| `22` | brightness | int | ~`10`–`1000` (white-mode brightness) |
| `23` | color temp | int | `0`–`1000` (0 = warm … 1000 = cool) |
| `24` | color (HSV) | string | 12-hex `HHHHSSSSVVVV` (H 0–360, S 0–1000, V 0–1000) |
| `25` | scene data | string | Tuya scene blob (encoded preset) |
| `26` | countdown | int | seconds remaining (0 = off) |

**Capability note:** these are RGB pixel strips with no white channel. Drive them in `colour` mode (`21=colour`, color in DP `24`, brightness in the HSV value component); white/color-temp mode reports "on" but produces no visible light. The per-zone/per-pixel animated patterns from the vendor app are cloud/app-managed (DP `25`) and aren't individually controllable over local Tuya — you get on/off, a single solid color, and brightness.
