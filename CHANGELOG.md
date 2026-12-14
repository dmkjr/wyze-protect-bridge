# Changelog

All notable changes to **Wyze Protect Bridge** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.6.0] - 2026-12-14

### Added
- **Generic `go2rtc` / RTSP Passthrough Mode (`EXTERNAL_CAMERAS`):**
  - Expose any non-Wyze camera (Reolink, Ring-MQTT, Amcrest, ESP32-CAM, or arbitrary RTSP URL) to UniFi Protect & Keystone through the same ONVIF + WS-Discovery + AAC bridge with deterministic synthetic MACs and persisted ONVIF ports (`onvif-bridge/registry.py`, `onvif-bridge/watchdog.py`).
- **Home Assistant OS Add-on & Unraid Community Applications Template:**
  - Added `repository.json` + `home_assistant/` (`config.yaml`, `DOCS.md`) pre-configured for `host_network: true`, `RTSP_PORT=8555`, and `DASHBOARD_PORT=8088`.
  - Added `unraid/wyze-protect-bridge.xml` for one-click Unraid Docker setup.
- **Engineering Hygiene, CI Linting & Live Integration Tests:**
  - Added `AGENTS.md`, `CONTRIBUTING.md`, `.github/dependabot.yml`, `ruff` lint checking in `.github/workflows/ci.yml`, and live `ThreadedTCPServer` HTTP/SOAP integration tests in `tests/test_onvif_bridge.py`.

## [1.5.0] - 2026-12-14

### Added
- **ONVIF PullPoint EventService for Motion & Doorbell Triggers (`onvif-bridge/events.py`):**
  - Advertises `http://www.onvif.org/ver10/events/wsdl` in `GetCapabilities` and `GetServices`, implementing `GetEventProperties`, `CreatePullPointSubscription`, `PullMessages`, `Renew`, `Unsubscribe`, and `SetSynchronizationPoint`.
  - Emits standard `tns1:RuleEngine/CellMotionDetector/Motion` (`IsMotion`) and `tns1:Device/Trigger/DigitalInput` (`LogicalState` for doorbells) notifications with automatic hold/clear timers.
  - Added `POST /api/events/<cam>` webhook endpoint (`{"kind": "motion"|"doorbell", "active": true}`) so Home Assistant, Wyze automations, or the Dashboard's new **⚡ Test Motion** button can trigger native UniFi Protect events.
- **Keystone AI Port Readiness & Live Status Panel (`onvif-bridge/server.py`, `onvif-bridge/ui.py`):**
  - Added optional `KEYSTONE_URL` environment variable with cached non-blocking reachability checks.
  - Computes per-camera **Keystone AI Readiness** (`✦ AI Ready` badge on cards + `Ready (4/4)` checklist in the Protect & Keystone Setup modal).

## [1.4.0] - 2026-12-14

### Added
- **AAC Audio Transcode for UniFi Protect & Keystone Smart Audio (`PROTECT_AUDIO_AAC=true`):**
  - Automatically registers `<cam>_protect` streams in `go2rtc` (`ffmpeg:<cam>#video=copy#audio=aac`) — zero video re-encoding, pure H.264 copy + AAC audio.
  - Advertises `AudioSourceConfiguration` and `AudioEncoderConfiguration` (`AAC`, 8 kHz) in ONVIF `GetProfiles`, unlocking live audio in UniFi Protect and Keystone's 9 Smart Audio alarms & speech transcripts.
- **Optional Dual-Profile ONVIF Substream (`PROTECT_SUBSTREAM=true`):**
  - Advertises a secondary `640×360` `Profile_<cam>_sub` in `GetProfiles` and routes `GetStreamUri` to `<cam>_sub` for faster Protect mobile/grid loading.
- **Deterministic MAC-Keyed Port Registry & Dynamic Fleet Sync (`onvif-bridge/registry.py`):**
  - Persists stable `MAC -> {port, enabled}` mappings in `/wyze-config/onvif-registry.json` so UniFi Protect never loses adopted cameras across restarts or newly added devices.
  - Polls `wyze-bridge` every 60s to hot-discover new cameras without restarting the container.
- **One-Click Protect Exposure & AI Port Slot Counter in Dashboard (`onvif-bridge/ui.py`):**
  - Toggle any Wyze camera **Protect ON / OFF** directly from the Dashboard (`POST /api/cameras/<name>/onvif`), dynamically binding/unbinding its ONVIF port and WS-Discovery advertisement.
  - Displays a live `N / 10 AI Port` slot counter, `AAC Audio ON / Video Only` badge, and an **In Protect** filter tab.

## [1.3.0] - 2026-12-14

### Added
- **Full ONVIF PTZ Service & Persistent Presets (`onvif-bridge/ptz.py`):**
  - Added `GetConfigurationOptions`, `AbsoluteMove`, `SetPreset`, `GotoPreset`, and `RemovePreset` alongside `ContinuousMove`, `RelativeMove`, `GotoHomePosition`, and `Stop` so UniFi Protect activates native PTZ joystick and preset controls.
  - Added rate-limit debouncing (`PTZ_MIN_INTERVAL=0.6s`), persistent preset storage (`/wyze-config/ptz-presets.json`), and preset recall buttons in the Dashboard PTZ pad.
- **WebRTC Stall Watchdog & Live Stream Health (`onvif-bridge/watchdog.py`):**
  - Monitors `go2rtc` `/api/streams` every 30s and automatically resets stalled `webrtc/wyze` producers with exponential backoff without disrupting healthy cameras.
  - Surfaces live per-camera telemetry (`Protect Connected`, `bytes_recv`, `Stalled` badge) and a one-click **↻ Reset Stream** button (`POST /api/restart-stream/<cam>`) on every Dashboard card.
- **12-Month Technical Roadmap (`docs/ROADMAP.md`):** Added prioritized P0–P3 engineering roadmap for contributors and agents.

## [1.2.0] - 2026-12-12

### Added
- **Optional Privacy-First Anonymous Telemetry:**
  - Added 24-hour anonymous heartbeat in `onvif-bridge/server.py` sending strictly `{ install_id, version, cameras }` (zero IPs, emails, camera names, or MACs), with one-line `TELEMETRY=false` opt-out.
  - Added ready-to-deploy open-source Cloudflare Worker counter (`telemetry-worker/worker.js` + `wrangler.toml`) that discards client IPs/headers and serves live 24h/7d/30d install & camera totals.
  - Added transparent **Privacy & Anonymous Telemetry** policy in `README.md`.

## [1.1.1] - 2026-12-12

### Security & Reliability
- Escaped all camera metadata in the Web Dashboard (`ui.py`) and replaced inline event handlers with delegated click listeners to prevent XSS.
- Added XML escaping in ONVIF SOAP & WS-Discovery responses, `64 KB` request body limits (`413 Payload Too Large`), `/health` endpoint + Docker `HEALTHCHECK`, auth enforcement on `/api/ptz/`, and redacted `ONVIF_PASS` from `/api/status`.
- Replaced example LAN IP and test MAC values with RFC 5737 / placeholder fixtures.

## [1.1.0] - 2026-12-12

### Added
- **Modern Light & Dark Web Dashboard (`DASHBOARD_PORT=8080`):**
  - System-aware Light & Dark themes (`prefers-color-scheme`) with persistent manual toggle.
  - Responsive 2/3/4-column camera grid with Live Video (`go2rtc` WebRTC/MSE) and Snapshot preview modes, search & PTZ filters, and live telemetry badges.
  - One-click copy for ONVIF adoption addresses and H.264 RTSP URLs, interactive PTZ control pad for Pan cameras (`POST /api/ptz/<cam>`), and a built-in **UniFi Protect & Keystone Setup** modal.
- **Product Graphics:** Added custom hero banner (`docs/images/hero-banner.jpg`) and 4-stage architecture diagram (`docs/images/architecture.jpg`) to `README.md`.

## [1.0.0] - 2026-12-12

### Added
- **Unified Docker Compose stack** combining the pure-Go Wyze Bridge (`IDisposable/docker-wyze-bridge:edge` + `go2rtc`) with our custom **UniFi Protect / Keystone ONVIF + PTZ Bridge** (`onvif-bridge/`).
- **Zero-dependency Python 3.13 ONVIF Bridge (`onvif-bridge/server.py`)**:
  - Dedicated ONVIF HTTP endpoint per camera with unique MAC address, serial number, and hardware ID so UniFi Protect adopts multiple cameras cleanly.
  - Built-in **ONVIF WS-Discovery** (`239.255.255.250:3702`) for zero-config auto-discovery in UniFi Protect.
  - Automatic camera discovery from `wyze-bridge`'s `/api/cameras` with optional `ONVIF_INCLUDE_CAMERAS` allowlist or explicit `cameras.json` / `ONVIF_CAMERAS` config.
  - Clean H.264 RTSP URI (`?video=h264`) and fast `/snapshot` JPEG proxy to prevent UniFi Protect live-player stalls on `PCMU/8000` audio.
  - **ONVIF PTZ Service** (`GetNodes`, `GetConfigurations`, `GetStatus`, `ContinuousMove`, `RelativeMove`, `GotoHomePosition`, `Stop`, `GetPresets`) wired to Wyze Cloud API for Pan cameras (`HL_PAN2`, `HL_PAN3`, `HL_PAN4`, `HL_PANP`, etc.).
  - Automatic **go2rtc RTSP port guard** to keep RTSP on `:8555` across restarts when co-located with Home Assistant's built-in `go2rtc` on `:8554`.
  - Optional HTTP Basic + WS-Security `UsernameToken` auth using constant-time `hmac.compare_digest`.
- **Remote network camera support** via `MODEL_OVERRIDES` + AWS KVS TURN relays (V4, V3, Pan V3 across remote subnets/VLANs without requiring a VPN).
- **Documentation & CI/CD**:
  - Full `README.md`, `CHANGELOG.md`, and [UniFi Protect & Keystone guide](docs/unifi-protect-keystone.md).
  - Unit test suite (`tests/test_onvif_bridge.py`) and GitHub Actions multi-arch (`linux/amd64`, `linux/arm64`) GHCR publishing workflow.

### Documentation & Attribution
- Credited [`mrlt8/docker-wyze-bridge`](https://github.com/mrlt8/docker-wyze-bridge) as the original foundation, alongside [`IDisposable/docker-wyze-bridge`](https://github.com/IDisposable/docker-wyze-bridge), [`AlexxIT/go2rtc`](https://github.com/AlexxIT/go2rtc), and [`seeARMS/keystone`](https://github.com/seeARMS/keystone).
- Expanded `README.md` and `docs/unifi-protect-keystone.md` with full setup instructions for adding local AI features (Smart Detections, Find Anything search, Event Descriptions, Face & License Plate Recognition) via Keystone's virtual AI Port.

### Removed
- All legacy Python `wyzecam` / closed-source TUTK SDK 4.2.1 (`libIOTCAPIs_ALL.so`) and MediaMTX code that no longer functions with 2025/2026 Wyze camera firmwares.
