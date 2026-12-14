<p align="center">
  <img src="docs/images/hero-banner.jpg" alt="Wyze Protect Bridge — ONVIF, PTZ, WebRTC, UniFi Protect + Keystone AI" width="100%" />
</p>

<p align="center">
  <a href="https://github.com/dmkjr/wyze-protect-bridge/releases/latest"><img src="https://img.shields.io/github/v/release/dmkjr/wyze-protect-bridge?color=2563eb&label=release" alt="Latest Release" /></a>
  <a href="https://github.com/dmkjr/wyze-protect-bridge/actions/workflows/ci.yml"><img src="https://github.com/dmkjr/wyze-protect-bridge/actions/workflows/ci.yml/badge.svg" alt="CI Status" /></a>
  <a href="https://github.com/dmkjr/wyze-protect-bridge/pkgs/container/wyze-protect-bridge"><img src="https://img.shields.io/badge/ghcr.io-multiarch-10b981?logo=docker&logoColor=white" alt="GHCR Multiarch" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-64748b" alt="AGPL-3.0 License" /></a>
</p>

# Wyze Protect Bridge

A free, open-source bridge that brings **Wyze cameras** (including **2025/2026 firmwares** and **remote-network cameras**) into **UniFi Protect**, **[Keystone](https://github.com/seeARMS/keystone)** (virtual AI Key & AI Port), Home Assistant, and any RTSP/WebRTC client — with **ONVIF auto-discovery** and **ONVIF PTZ** support.

No legacy Python TUTK 4.2.1 binaries. No MediaMTX. No firmware downgrades.

## Why This Exists

- **2025/2026 Wyze firmware broke legacy TUTK bridges:** Older Python bridges relying on `libIOTCAPIs_ALL.so` (TUTK SDK 4.2.1) time out with `IOTC_ER_TIMEOUT (-13)` on Wyze Cam V4 (`4.52.9.5332+`), V3 (`4.36.16+`), and Pan V3 (`4.50.17+`).
- **Remote cameras need TURN relays:** Cameras on different networks/VLANs under the same Wyze account require AWS KVS TURN relays over WebRTC.
- **UniFi Protect & Keystone need clean ONVIF:** UniFi Protect adopts third-party cameras over ONVIF with unique MACs, WS-Discovery, and clean H.264 RTSP (without `PCMU/8000` audio stalling playback).

**Wyze Protect Bridge** combines:
1. **`wyze-bridge`** ([`IDisposable/docker-wyze-bridge:edge`](https://github.com/IDisposable/docker-wyze-bridge)) — pure-Go + `go2rtc` bridge supporting both **LAN TUTK** (V2/Pan V2) and **Wyze WebRTC + AWS TURN** (V4/V3/Pan V3, local or remote).
2. **`onvif-bridge`** (`ghcr.io/dmkjr/wyze-protect-bridge`) — lightweight Python 3.13 zero-dependency ONVIF + WS-Discovery + PTZ server built specifically for UniFi Protect & Keystone.

## Architecture

<p align="center">
  <img src="docs/images/architecture.jpg" alt="Wyze Protect Bridge 4-Stage Architecture" width="100%" />
</p>

- **Control Dashboard:** `http://<HOST_IP>:8080` — modern Light & Dark mode UI with live video/snapshot previews, one-click ONVIF & RTSP copy, interactive PTZ control pads, and a UniFi Protect / Keystone adoption modal.
- **Wyze Bridge WebUI:** `http://<HOST_IP>:5000` · **go2rtc API:** `http://<HOST_IP>:1984` · **RTSP:** `rtsp://<HOST_IP>:8555/<cam>?video=h264`
- **ONVIF Endpoints:** `http://<HOST_IP>:8001`, `:8002`, … (auto-discovered via UDP `239.255.255.250:3702`)

## Quick Start

### 1. Prerequisites
- A Linux/Docker host on the same LAN as your UniFi Protect console.
- A Wyze Developer API Key & Key ID from the [Wyze Developer Console](https://developer-api-console.wyze.com/#/apikey/view).

### 2. Configure & Start

```bash
git clone https://github.com/dmkjr/wyze-protect-bridge.git
cd wyze-protect-bridge
cp .env.example .env
```

Edit `.env` and fill in `HOST_IP`, `WYZE_EMAIL`, `WYZE_PASSWORD`, `WYZE_API_ID`, and `WYZE_API_KEY`, then start the stack:

```bash
docker compose up -d
```

Open **`http://<HOST_IP>:8080`** for the modern **Wyze Protect Bridge Dashboard** (with Light/Dark mode, live streams, PTZ controls, and one-click Protect adoption details), or **`http://<HOST_IP>:5000`** for the underlying `wyze-bridge` UI.

### 3. Adopt into UniFi Protect & Add Local AI with Keystone

See the full walkthrough in [docs/unifi-protect-keystone.md](docs/unifi-protect-keystone.md):
1. In **UniFi Protect → Settings → System → Advanced**, enable **Discover Third-Party Cameras**.
2. Open **UniFi Protect → UniFi Devices**: your Wyze cameras will auto-appear via WS-Discovery (or click the **`?`** icon → **Try Advanced Adoption** and enter `<HOST_IP>:8001`, `<HOST_IP>:8002`, etc.).

## Adding Local AI Functionality with Keystone

By default, third-party ONVIF cameras in UniFi Protect record continuously but do not get UniFi's AI smart detections unless paired with Ubiquiti's paid AI Port ($199) and AI Key ($799).

By pairing **Wyze Protect Bridge** with **[Keystone](https://github.com/seeARMS/keystone)** (a free, open-source virtual AI Key and AI Port for UniFi Protect), your Wyze cameras get full native Protect AI features using local models — **no cloud subscriptions and no extra Ubiquiti hardware**:

- **Smart Detections (Virtual AI Port):** Person, vehicle, animal, package, and audio detections, plus custom zones, line crossing, and loitering on your Wyze cameras inside Protect.
- **Plain-English & Photo Search (Find Anything):** Search your Wyze footage natively in Protect's search bar (e.g. *"UPS driver carrying a box"* or *"red car today"*).
- **AI Event Descriptions:** Local vision-model summaries (via Ollama or API) written directly onto Protect events and tags.
- **Face & License Plate Recognition:** Recognize known faces and license plates on your Wyze cameras right inside Protect's **Faces** and **Known Vehicles** tabs.
- **Smart Audio & Speech Transcripts:** Detect barking, baby crying, alarms, glass break, and transcribe speech directly on the Protect timeline.

### Quick Keystone Setup
1. Install Keystone on your Docker host or Home Assistant ([keystone.armstr.ng/docs/install](https://keystone.armstr.ng/docs/install/)) and adopt it in **UniFi Protect → UniFi Devices**.
2. In **UniFi Protect → UniFi Devices**, open your adopted Keystone **AI Port** → **Pair Cameras**, and select your adopted Wyze cameras.
3. Enable Smart Detections, Event Descriptions, Faces, and License Plates in Keystone and Protect.

Full step-by-step instructions are in [docs/unifi-protect-keystone.md](docs/unifi-protect-keystone.md).

## Camera Compatibility

| Camera Model | Wyze Code | Transport | Remote Networks | PTZ |
|---|---|---|---|---|
| Wyze Cam V4 (2K) | `HL_CAM4` | WebRTC + AWS TURN | Yes | — |
| Wyze Cam V3 | `WYZE_CAKP2JFUS` | WebRTC + AWS TURN | Yes | — |
| Wyze Cam Pan V3 | `HL_PAN3` | WebRTC + AWS TURN | Yes | Requires separate TUTK control |
| Wyze Cam V2 | `WYZEC1-JZ` | LAN TUTK | LAN only | — |
| Wyze Cam Pan V2 | `HL_PAN2` | LAN TUTK | LAN only | Requires compatible TUTK control |
| Wyze Cam V3 Pro | `HL_CAM3P` | LAN TUTK / WebRTC | Via WebRTC | — |
| Wyze Doorbell V2 | `HL_DB2` | LAN TUTK / WebRTC | Via WebRTC | — |

See [PTZ setup](docs/unifi-protect-keystone.md#4-using-ptz-controls) for control requirements.

## Configuration Reference

| Variable | Default | Description |
|---|---|---|
| `HOST_IP` | *(required)* | LAN IP of the Docker host running this stack |
| `WYZE_EMAIL` | *(required)* | Wyze account email |
| `WYZE_PASSWORD` | *(optional)* | Wyze account password (not needed if `config/wyze-bridge.state.json` already has a valid token) |
| `WYZE_API_ID` | *(required)* | Wyze Developer API Key ID |
| `WYZE_API_KEY` | *(required)* | Wyze Developer API Key |
| `BRIDGE_PORT` | `5000` | WebUI port for `wyze-bridge` |
| `DASHBOARD_PORT` | `8080` | Port for the modern Light/Dark Wyze Protect Bridge Dashboard (`0` to disable) |
| `RTSP_PORT` | `8555` | RTSP port for `go2rtc` (defaults to `8555` to avoid colliding with Home Assistant's `:8554`) |
| `MODEL_OVERRIDES` | `HL_CAM4:is_webrtc=true;WYZE_CAKP2JFUS:is_webrtc=true;HL_PAN3:is_webrtc=true` | Semicolon-separated model overrides passed to `wyze-bridge` |
| `ONVIF_BASE_PORT` | `8001` | Starting TCP port for auto-discovered ONVIF camera endpoints |
| `ONVIF_INCLUDE_CAMERAS` | *(all)* | Optional comma-separated allowlist of camera names (e.g. `man_cave,dayroom_cam`) |
| `ONVIF_USER` / `ONVIF_PASS` | `wyze` / `wyze1234` | Credentials for ONVIF adoption |
| `ONVIF_AUTH_REQUIRED` | `false` | Set `true` to enforce HTTP Basic / WS-Security UsernameToken auth on ONVIF SOAP requests |
| `WS_DISCOVERY` | `true` | Enable UDP multicast WS-Discovery (`239.255.255.250:3702`) for UniFi Protect auto-discovery |
| `ONVIF_EVENTS` | `true` | Expose ONVIF PullPoint `EventService` (`CellMotionDetector/Motion` & `DigitalInput` doorbell triggers) + `POST /api/events/<cam>` webhook |
| `PROTECT_AUDIO_AAC` | `true` | Auto-register H.264-copy + AAC audio streams (`<cam>_protect`) in `go2rtc` for UniFi Protect live audio & Keystone Smart Audio detections |
| `PROTECT_SUBSTREAM` | `false` | Set `true` to advertise a second `640×360` ONVIF substream profile (`Profile_<cam>_sub`) for Protect multi-view grids |
| `PROTECT_TWO_WAY_AUDIO` | `false` | Set `true` to advertise ONVIF Profile T two-way audio backchannel (`AudioOutputConfiguration` / `AudioDecoderConfiguration`) |
| `KEYSTONE_URL` | *(empty)* | Optional URL of your Keystone instance (e.g. `http://192.168.1.55:8000`) to display live Keystone reachability in the Dashboard |
| `EXTERNAL_CAMERAS` | *(empty)* | Optional JSON array of non-Wyze RTSP/`go2rtc` cameras (Reolink, Ring, Amcrest, ESP32-CAM) to expose through the same ONVIF + WS-Discovery bridge |
| `TELEMETRY` | `true` | Set `false` to opt out of anonymous install & camera-count telemetry |

## Platform Installers (Home Assistant OS & Unraid)

- **Home Assistant OS Add-on:** Add `https://github.com/dmkjr/wyze-protect-bridge` in **Settings → Add-ons → Add-on Store → ⋮ → Repositories** and install **Wyze Protect Bridge** (uses `host_network: true`, `RTSP_PORT=8555`, and `DASHBOARD_PORT=8088` to avoid colliding with HA's built-in `go2rtc`).
- **Unraid:** Import [`unraid/wyze-protect-bridge.xml`](unraid/wyze-protect-bridge.xml) into your Unraid Docker templates.

## Privacy & Anonymous Telemetry

We respect your privacy. **Wyze Protect Bridge does not track, log, or transmit anything outside of anonymous download/install counts and total camera counts** so we know how many devices are running on the bridge.

- **What is sent (at most once every 24 hours when `TELEMETRY=true`):**
  ```json
  { "install_id": "<random-uuid>", "version": "1.2.0", "cameras": 4 }
  ```
- **What is NEVER collected or stored:** IP addresses, Wyze emails/credentials, camera names, MAC addresses, network topology, or any video/audio data.
- **One-line opt-out:** Set `TELEMETRY=false` in `.env` to disable telemetry completely. The full telemetry collector source is open-source in [`telemetry-worker/worker.js`](telemetry-worker/worker.js).

## Credits & License

- **Original Foundation:** Deepest credit to [`mrlt8/docker-wyze-bridge`](https://github.com/mrlt8/docker-wyze-bridge), who pioneered local Wyze camera bridging and inspired this entire ecosystem. Although the original upstream repository is no longer actively maintained, this project carries the torch forward and is actively maintained for modern Wyze firmwares and UniFi Protect.
- **Streaming Engine:** Powered by [`IDisposable/docker-wyze-bridge`](https://github.com/IDisposable/docker-wyze-bridge) (Go rewrite) and [`AlexxIT/go2rtc`](https://github.com/AlexxIT/go2rtc).
- **AI Integration:** Built to pair seamlessly with [`seeARMS/keystone`](https://github.com/seeARMS/keystone) (by Colin Armstrong) for UniFi Protect.
- **License:** AGPL-3.0 (see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)). v2.0.0+ bundles the pinned AGPL-3.0 wyze-bridge engine + go2rtc so one container replaces the old two-container stack — see [docs/SELF-CONTAINED.md](docs/SELF-CONTAINED.md). Versions ≤ v1.4.0 were MIT.