# Adopting Wyze Cameras in UniFi Protect & Keystone

This guide walks through adopting your Wyze cameras into **UniFi Protect** via ONVIF and pairing them with **[Keystone](https://github.com/seeARMS/keystone)** for local AI detections, event descriptions, face/license-plate recognition, and Find Anything search.

## 1. Enable Third-Party Cameras in UniFi Protect

1. Open UniFi Protect → **Settings** → **System** → **Advanced**.
2. Enable **Discover Third-Party Cameras**.

When Protect combines different cameras on a shared address, set `PTZ_CONTROLLER_IP` to the console address and `PROTECT_DISCOVERY_CAMERA` to the exact bridge name of its adopted camera. Only that camera is advertised to that console. An unknown name sends no matches. Other clients and direct ONVIF ports are unchanged. Use distinct addresses when adopting more cameras on a console that merges ports. Verify the camera type, port, video profile and PTZ capability together after discovery.

## 2. Adopt Your Wyze Cameras

With `WS_DISCOVERY=true` (enabled by default), each camera exposed by `onvif-bridge` responds to UniFi Protect's multicast ONVIF probes on `239.255.255.250:3702`.

- **Auto-Discovery:** Open **UniFi Protect → UniFi Devices**. Within ~30 seconds, your cameras appear as `Wyze <Model> (<Nickname>)` with a **Click to Adopt** prompt.
- **Manual / Advanced Adoption:** If a camera doesn't auto-appear (e.g. across VLANs without mDNS/multicast forwarding):
  1. In **UniFi Devices**, click the **`?`** icon next to the Search bar under **Overview**.
  2. Click **Try Advanced Adoption**.
  3. Enter the camera's ONVIF `IP:Port` (e.g. `192.168.1.50:8001`, `192.168.1.50:8002`) and your `ONVIF_USER` / `ONVIF_PASS` (default: `wyze` / `wyze1234`).

## 3. Add Local AI Functionality with Keystone

Third-party ONVIF cameras in UniFi Protect normally only get continuous recording. Pairing them with **[Keystone](https://github.com/seeARMS/keystone)** unlocks Protect's full AI feature set locally with zero cloud fees:

### Install Keystone (Docker Compose)
If you don't have Keystone installed yet:

```bash
mkdir keystone && cd keystone
curl -fsSLO https://raw.githubusercontent.com/seeARMS/keystone/main/docker-compose.yml
curl -fsSLO https://raw.githubusercontent.com/seeARMS/keystone/main/scripts/setup-compose.py
python3 setup-compose.py
docker compose up -d
```

*(Other install methods — Home Assistant OS add-on, Proxmox LXC, Unraid, macOS Apple Silicon — are covered at [keystone.armstr.ng/docs/install](https://keystone.armstr.ng/docs/install/).)*

### Adopt Keystone & Pair Your Wyze Cameras
1. Open **UniFi Protect → UniFi Devices** and adopt **Keystone** as a virtual **AI Key** and **AI Port** (enable the virtual AI Port in Keystone's config/dashboard — supports up to 10 HD third-party ONVIF cameras).
2. In **UniFi Protect → UniFi Devices**, click your adopted **AI Port** → **Pair Cameras**.
3. Select the Wyze ONVIF cameras you adopted in Step 2 (e.g., *Man Cave*, *Dayroom Cam*, *Living Room*).
4. In each paired Wyze camera's Protect settings (**Recording Mode / Detection Settings**), turn on:
   - **Smart Detections:** Person, Vehicle, Animal, Package, and Smart Audio alarms
   - **Detection Zones / Line Crossing / Loitering**
   - **Face Recognition & License Plate Recognition** (if enabled in Keystone)
   - **Event Descriptions & Find Anything** (plain-English search across all Wyze clips in Protect's native search bar)

For tuning vision models (Ollama / local GPU / Apple Silicon) and per-feature switches, see the [Keystone After-Adoption Guide](https://keystone.armstr.ng/docs/after-adoption/).

## 4. Using PTZ Controls

The bridge advertises PTZ only after the control service returns a valid camera position. The default WebRTC stream on Pan V3 delivers video but cannot drive the motor. A TUTK connection also needs a go2rtc build that implements Wyze position, rotation and stop commands.

For a Pan V3 reachable on a private routed network, set `PAN3_DIRECT_CAMERAS` to the exact comma-separated bridge names and `PTZ_CONTROLLER_IP` to Protect's LAN address. Enable ONVIF authentication where possible. Without it, only the controller IP can send direct ONVIF motor commands. To also allow one trusted workstation to control the camera from the dashboard, set `PTZ_DASHBOARD_IP` to its fixed LAN address and open `http://HOST_IP:DASHBOARD_PORT` directly. The dashboard checks the browser origin and JSON content type. Leave this blank on shared or proxied networks. The bundled helper uses the existing Wyze session to resolve each selected camera by MAC, then opens a separate DTLS motor session. Video stays on WebRTC. Hovering over the direction pad or focusing a button reads the position to prepare the connection without moving the camera. Each idle session closes after two minutes. During a move the dashboard keeps only the latest directional tap and discards it after 1.2 seconds or on failure. The helper reads the camera address from a private pipe.

For an external control bridge instead, set `PTZ_BRIDGE_URL` to a trusted private Wyze bridge running a TUTK session. The control camera must match the video camera by both name and MAC. Leave the variable empty to use the existing Wyze bridge. Verify `GET /api/cameras/<name>/ptz` returns the matching camera, status `ok` and horizontal and vertical coordinates. A 501 means that transport lacks PTZ. Keep the control bridge private and enable ONVIF authentication before enabling motors.

If both directions are reversed in the video, add that camera’s exact bridge name to `PAN3_INVERT_PTZ` (comma-separated). This affects only cameras also listed in `PAN3_DIRECT_CAMERAS`. The dashboard and ONVIF use the same corrected axes. Saved presets keep their physical targets.

Use `PAN3_1080P` for comma-separated Pan V3 names whose RTSP stream has been measured at 1920×1080. This corrects the ONVIF and dashboard metadata without transcoding. If a relay loses its video header on reconnect, test go2rtc video-only preload for the affected stream and check that the producer stays connected through a relay restart.

Direct Pan V3 ONVIF joystick commands move up to six degrees per axis per step. A held direction repeats at most three times over 1.5 seconds unless renewed. A newer direction or Stop cancels pending steps. Relative moves and dashboard taps remain single steps of up to 15 degrees per axis. Stop is forwarded to the controller. The bridge reports motion state as unknown because the position API supplies no motor state. If the startup check fails for all six attempts, correct the control connection and restart the ONVIF service when safe.

## Troubleshooting

- **Black video screen in Protect:** Verify `rtsp://<HOST_IP>:8555/<cam>?video=h264` is reachable and that `wyze-bridge` shows the camera streaming at `http://<HOST_IP>:5000`. If a WebRTC camera stalls, restart `go2rtc` via `curl -X POST http://<HOST_IP>:1984/api/restart`.
- **Port 8554 already in use (Home Assistant co-location):** Keep `RTSP_PORT=8555` in `.env`. The `onvif-bridge` RTSP guard automatically updates `go2rtc.yaml` and restarts `go2rtc` if it ever resets to `:8554`.
- **Remote cameras not streaming:** Confirm `wyze-bridge` is using `:edge` (or newer) so `/internal/wyze/webrtc/<cam>` returns `"urls"` (plural) for AWS TURN servers.

### Checking video and motor health

The dashboard checks the camera stream and its AAC relay separately. For a camera paired with a Keystone AI Port, look at both `health.state` and `health.relay_state` in the dashboard status. A healthy camera can have a stalled relay. An idle relay can also mean there is no viewer or recorder attached. A failed poll reports unknown status. The relay badge requires active streams, ONVIF, AAC and events, plus a successful HTTP check when you configure a Keystone endpoint. Point that check at a health URL that returns a 2xx response. Verify recording playback, face matches and historical processing in Protect separately.

Stream refresh uses the original single source only when the watchdog has observed it. If it has seen only a temporary signaling address or multiple sources, it leaves the registration alone. Check the source configuration before retrying. Direct Pan V3 dashboard refresh uses the same access checks as motor control.

For a Pan V3, test short arrow presses and holds separately. A normal Protect pan starts with a six-degree target step, bounded by travel limits. Fine input below a quarter of full speed and subsequent steps remain proportional. Use Stop on the bridge pad to cancel pending movement. Confirm actual movement and continuous recording in playback after each test.

For Linux host networking with multiple cameras on one recorder, see the [dedicated DHCP address guide](../ops/multi-ip.md).
