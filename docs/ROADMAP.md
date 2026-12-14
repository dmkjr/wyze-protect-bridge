# Wyze Protect Bridge — 12-Month Technical Audit & Prioritized Roadmap

**Repository:** `dmkjr/wyze-protect-bridge` (current baseline: **`v1.2.0`**)  
**Target Ecosystem:** Wyze Cameras (2025/2026 firmwares + remote networks) → `wyze-bridge` (Go + `go2rtc`) → `onvif-bridge` → **UniFi Protect 7.x** → **Keystone** (Virtual AI Key & AI Port)

---

## 1. Current Baseline Audit (`v1.2.0`)

### What Works Today
- **Modern streaming foundation:** Legacy Python `wyzecam` / closed-source TUTK `4.2.1` (`libIOTCAPIs_ALL.so`) and MediaMTX are completely removed. The stack runs on `IDisposable/docker-wyze-bridge:edge` (pure Go + `go2rtc`), delivering:
  - **LAN TUTK** for V2 (`WYZEC1-JZ`), Pan V2 (`HL_PAN2`), and V3 Pro (`HL_CAM3P`).
  - **Wyze WebRTC + AWS KVS TURN** for V4 (`HL_CAM4`), V3 (`WYZE_CAKP2JFUS`), and Pan V3 (`HL_PAN3`) — proven live both locally (`living_room`, `dragon`, `dayroom_cam`) and across remote networks (`debi_1`, `debi_2`, `camper`).
- **UniFi Protect ONVIF adoption:** [server.py](onvif-bridge/server.py) (817 lines, zero third-party Python deps) exposes per-camera ONVIF ports (`8001`, `8002`, …) with unique MACs/serials, UDP WS-Discovery (`239.255.255.250:3702`), clean `?video=h264` RTSP URIs, `/snapshot` proxy, and an automatic `:8555` RTSP port guard for Home Assistant co-location.
- **Light/Dark Web Dashboard:** [ui.py](onvif-bridge/ui.py) (765 lines) provides system-aware Light/Dark mode, live `go2rtc` embeds, snapshot mode, one-click ONVIF/RTSP copy, PTZ pad, and a Protect/Keystone setup modal.
- **Security & Telemetry:** XSS/XML escaping, `64 KB` POST body limits, `/health` + Docker `HEALTHCHECK`, optional WS-Security/Basic auth, and privacy-first anonymous install/camera counts via [telemetry-worker/worker.js](telemetry-worker/worker.js).

### Critical Gaps Identified in Live Deployment
1. **PTZ motor control is unverified end-to-end:** `send_wyze_ptz()` in [server.py](onvif-bridge/server.py) posts a best-effort `action_key: "ptz_move"` to `api.wyzecam.com/app/v2/auto/run_action`. Wyze Pan V3 (`HL_PAN3`) and Pan V2 (`HL_PAN2`) use specific Wyze IoT/property or TUTK rotary payloads that must be live-tested and mapped cleanly to ONVIF `ContinuousMove`, `RelativeMove`, `AbsoluteMove`, `Stop`, and `Presets`.
2. **Audio disabled for Protect (`?video=h264`):** We stripped `PCMU/8000` audio so UniFi Protect's live player wouldn't stall. However, **Keystone's 9 Smart Audio alarms and Speech-to-Text transcripts require AAC audio** in Protect's RTSP stream.
3. **WebRTC stream stalls require manual recovery:** In live testing, `dayroom_cam` negotiated `webrtc/wyze` (`H264`) and stalled at `0 bytes_recv` until `go2rtc` was restarted. We need automatic per-stream stall detection and self-healing.
4. **Static camera list on startup:** `onvif-bridge` loads cameras once at boot (`load_cameras_from_config()`). Adding/enabling cameras (`living_room`, `dragon`, `debi_1`, `debi_2`, `camper`) currently requires editing `cameras.json` or restarting the container.
5. **Single ONVIF stream profile:** UniFi Protect and Keystone perform best with **dual profiles** (High-res Main stream for recording/AI + Low-res Sub stream for multi-view grid previews).
6. **Unsupported / sleeping models:** Doorbell Duo (`GW_DBD`) and Battery Cam Pro (`AN_RSCW`) do not yet stream reliably into Protect.
7. **Single-file monolith:** `onvif-bridge/server.py` (817 lines) combines HTTP serving, ONVIF SOAP generation, WS-Discovery, PTZ, RTSP port guard, dashboard API, and telemetry — splitting into clean modules will make multi-agent development much safer.

---

## 2. Target 12-Month Architecture

```mermaid
flowchart LR
    Cams["Wyze Cameras\n(V4 / V3 / Pan V3 / V2 / Remote / Doorbell)"]
    WB["wyze-bridge\n(Go + go2rtc: WebRTC/TURN + TUTK\n+ optional AAC transcode)"]
    Guard["Watchdog & Sync\n(RTSP :8555 Guard +\nStall Auto-Recovery +\nHot-Reload Camera Sync)"]
    ONVIF["onvif_bridge Package\n(Dual-Profile ONVIF +\nWS-Discovery + Verified PTZ +\nONVIF Motion Events)"]
    UI["Light/Dark Dashboard\n(Live Health Telemetry +\nPTZ Presets + Keystone Readiness)"]
    Protect["UniFi Protect 7.x\n(Native Adoption + Live View +\nPTZ Joystick + Audio)"]
    Keystone["Keystone AI\n(Virtual AI Key + AI Port:\nSmart Detections, Audio,\nFaces, Plates, Find Anything)"]

    Cams --> WB
    WB --> Guard
    WB --> ONVIF
    Guard --> ONVIF
    ONVIF --> UI
    ONVIF --> Protect
    Protect --> Keystone
```

---

## 3. Priority-Ordered 12-Month Roadmap (Agent-Executable Work Packages)

> [!IMPORTANT]
> Every work package below is structured so an independent coding agent can pick it up directly: it specifies **exact files**, **implementation steps**, **acceptance criteria**, and **verification commands**.

---

### P0 — Months 1–2: Verified PTZ, Stream Reliability, AAC Audio, & Full Fleet Adoption

#### `P0-1`: Verified End-to-End ONVIF PTZ Control (`HL_PAN3`, `HL_PAN2`, `HL_PAN4`, `HL_PANP`)
- **Goal:** Make UniFi Protect's native PTZ joystick, Home button, and Presets physically move Wyze Pan cameras reliably, and expose the same working controls in the Dashboard.
- **Files to touch:**
  - `onvif-bridge/server.py` (extract to `onvif-bridge/ptz.py`)
  - `onvif-bridge/ui.py`
  - `tests/test_onvif_bridge.py`
- **Implementation Blueprint:**
  1. Live-test Wyze's actual Pan V3 (`HL_PAN3`) motor control APIs against `Dayroom Cam` (`192.168.1.113`) using the active `access_token` from `/wyze-config/wyze-bridge.state.json`:
     - Test Wyze Cloud `set_property` / `set_property_list` / `run_action` endpoints (`api.wyzecam.com/app/v2/device/set_property` and `api.wyzecam.com/app/v2/auto/run_action`) for Pan V3 rotary/cruise/reset commands.
     - Investigate whether `IDisposable/docker-wyze-bridge`'s `/api/cameras/{name}/property` or WebRTC/TUTK command channel exposes pan/tilt commands; if TUTK is required for Pan V2 (`HL_PAN2`), support a pluggable PTZ backend (`cloud` vs `tutk`).
  2. Implement full ONVIF PTZ WSDL (`http://www.onvif.org/ver20/ptz/wsdl`) actions required by UniFi Protect:
     - `GetNodes`, `GetNode`, `GetConfigurations`, `GetConfiguration`, **`GetConfigurationOptions`** (Protect queries this to enable the PTZ joystick UI!), `GetStatus`
     - `ContinuousMove` (map `x`/`y` velocity to directional step + rate-limiting debounce so Protect hold-to-pan doesn't flood Wyze's API), `RelativeMove`, `AbsoluteMove`, `Stop`
     - `GetPresets`, **`SetPreset`**, `GotoPreset`, `RemovePreset` (persisted in `/wyze-config/ptz-presets.json`), `GotoHomePosition`.
  3. Add preset save/recall buttons to the PTZ bar in [ui.py](onvif-bridge/ui.py).
- **Acceptance Criteria:**
  - Clicking Left/Right/Up/Down/Home in UniFi Protect's live view physically moves `Dayroom Cam` within 2 seconds and returns `200 OK` SOAP responses with zero unhandled-action logs.
  - Unit tests cover `GetConfigurationOptions`, `ContinuousMove`, `RelativeMove`, `Stop`, `SetPreset`, `GotoPreset`, and rate-limit debouncing.

#### `P0-2`: WebRTC Stall Watchdog & Self-Healing Stream Recovery
- **Goal:** Eliminate black screens in UniFi Protect when a Wyze WebRTC camera stops sending video frames (e.g., `dayroom_cam` hanging at `0 bytes_recv`).
- **Files to touch:**
  - `onvif-bridge/server.py` (new background thread `stream_watchdog_loop()`)
  - `tests/test_onvif_bridge.py`
- **Implementation Blueprint:**
  1. Every 30 seconds, query `GET {GO2RTC_URL}/api/streams`.
  2. For each active stream that has `consumers` (e.g., UniFi Protect's `Media Server (www.ui.com)` RTSP consumer) AND a `webrtc/wyze` producer whose `bytes_recv` has not increased across 2 consecutive checks (60s):
     - Log a structured warning `[watchdog] Stalled stream <cam> (0 bytes in 60s); resetting producer`.
     - Reset **only that stream** via `DELETE {GO2RTC_URL}/api/streams?src=<cam>` followed by re-registering its producer URL (or `POST {GO2RTC_URL}/api/restart` with exponential backoff if >50% of streams stall).
  3. Expose per-camera `bytes_recv`, `consumers_count`, and `watchdog_resets` in `/api/status` so the Dashboard shows real live health.
- **Acceptance Criteria:**
  - Simulated stalled stream triggers automatic recovery within 60–90s without disconnecting healthy cameras.
  - Unit tests mock `/api/streams` with zero-delta `bytes_recv` and verify targeted reset + backoff.

#### `P0-3`: AAC Audio Transcode Option & Dual-Profile ONVIF (Unlocking Keystone Smart Audio)
- **Goal:** Enable live audio in UniFi Protect **and** unlock Keystone's 9 Smart Audio alarms + Speech-to-Text transcripts on Wyze cameras, plus provide a low-bitrate sub-stream for Protect's multi-view grid.
- **Files to touch:**
  - `onvif-bridge/server.py`
  - `docker-compose.yml`, `.env.example`, `README.md`
  - `tests/test_onvif_bridge.py`
- **Implementation Blueprint:**
  1. Add `PROTECT_AUDIO_AAC=true|false` (default `true` once verified): when enabled, register a companion `go2rtc` virtual stream `<cam>_protect` with source `ffmpeg:<cam>#video=copy#audio=aac` (CPU cost is near-zero since video is copied untouched and only 8 kHz mono PCMU audio is transcoded to AAC!).
  2. Point ONVIF `GetStreamUri` for Main Profile (`Profile_<cam>`) to `rtsp://{HOST_IP}:{RTSP_PORT}/{cam}_protect` (when AAC enabled) or `rtsp://{HOST_IP}:{RTSP_PORT}/{cam}?video=h264` (video-only fallback).
  3. Add a second ONVIF Media Profile (`Profile_<cam>_sub`) in `GetProfiles` / `GetStreamUri` (optional `PROTECT_SUBSTREAM=true`, backed by `ffmpeg:<cam>#video=h264#width=640#audio=aac` or `go2rtc` SD subtype) so UniFi Protect has both HQ and LQ profiles.
  4. Include `AudioSourceConfiguration` and `AudioEncoderConfiguration` (`AAC`, 16 kHz / 32 kbps) in `GetProfiles` when `PROTECT_AUDIO_AAC=true`.
- **Acceptance Criteria:**
  - Live audio plays cleanly in UniFi Protect on `Man Cave` and `Dayroom Cam` without stalling video.
  - Keystone Smart Audio detects speech/barking on a paired Wyze camera.

#### `P0-4`: Dynamic Camera Sync & One-Click Fleet Exposure in Dashboard
- **Goal:** Make adding all working cameras (`living_room`, `dragon`, `debi_1`, `debi_2`, `camper`, `man_cave`, `dayroom_cam`) to Protect effortless without manually editing JSON or restarting containers.
- **Files to touch:**
  - `onvif-bridge/server.py`, `onvif-bridge/ui.py`
  - `tests/test_onvif_bridge.py`
- **Implementation Blueprint:**
  1. Persist camera-to-ONVIF-port assignments in `/wyze-config/onvif-registry.json` (keyed by MAC) so port numbers **never shift** across restarts or new camera discoveries (critical because UniFi Protect binds adopted cameras to `IP:PORT`!).
  2. Poll `{WYZE_BRIDGE_URL}/api/cameras` every 60s; automatically spin up ONVIF listeners for newly discovered/enabled cameras and update WS-Discovery responses live.
  3. Add an **Expose to Protect** toggle per camera in the Dashboard (`POST /api/cameras/<name>/onvif` with `{ enabled: true|false }`).
- **Acceptance Criteria:**
  - Port assignments remain 100% deterministic by MAC across restarts.
  - Toggling a camera ON in the Dashboard immediately starts its ONVIF port and announces it via WS-Discovery within 5s.

---

### P1 — Months 3–5: Deep Keystone AI & UniFi Protect Integration

#### `P1-1`: Keystone AI Port Readiness & Slot Budget Dashboard
- **Goal:** Give users instant visibility into whether each Wyze camera is ready for Keystone's virtual AI Port (and how many of Keystone's 10 HD camera slots are used).
- **Files to touch:**
  - `onvif-bridge/server.py`, `onvif-bridge/ui.py`, `docs/unifi-protect-keystone.md`
- **Implementation Blueprint:**
  1. Add optional `KEYSTONE_URL` env var (e.g. `http://192.168.1.55:8000` or wherever Keystone runs).
  2. Compute a per-camera **Keystone Readiness Score** from live `go2rtc` stream inspection:
     - H.264 video active (`bytes_recv > 0`)
     - AAC audio active (required for Smart Audio & Speech Transcripts)
     - Stable RTSP endpoint reachable on `RTSP_PORT`
     - ONVIF WS-Discovery active
  3. Display a **Keystone Readiness** badge and AI Port slot counter (`X / 10 HD slots`) in the top bar and inside the Protect & Keystone Setup modal.

#### `P1-2`: ONVIF Motion Event Forwarding (`PullPointSubscription`)
- **Goal:** Forward Wyze motion alerts into UniFi Protect as native ONVIF motion events (`tns1:RuleEngine/CellMotionDetector/Motion`), enabling motion-only recording even on cameras not paired with an AI Port.
- **Files to touch:**
  - `onvif-bridge/events.py` (new module), `onvif-bridge/server.py`
- **Implementation Blueprint:**
  1. Subscribe to `wyze-bridge`'s SSE event stream or MQTT `<topic>/<cam>/motion` topic.
  2. Advertise `http://www.onvif.org/ver10/events/wsdl` in `GetServices` / `GetCapabilities` and implement `CreatePullPointSubscription`, `PullMessages`, `Renew`, `Unsubscribe`.
  3. Emit `IsMotion=true/false` XML notifications when Wyze alerts fire.

#### `P1-3`: Doorbell Duo (`GW_DBD`) & Battery Cam Pro (`AN_RSCW`) Investigation
- **Goal:** Bring `Theos Front Door` (`GW_DBD`) and `Bird Feeder` (`AN_RSCW`) online into the bridge.
- **Files to touch:**
  - Research upstream `IDisposable/docker-wyze-bridge` issues/PRs for `GW_DBD` and `AN_RSCW` wakeup flows.
  - Document findings and add optional on-demand wake trigger (`POST /api/cameras/<name>/wake`) if Wyze requires a cloud wakeup push before `wyze-mars-webcsrv.wyzecam.com` sends media.

#### `P1-4`: Two-Way Audio Backchannel (ONVIF Profile T)
- **Goal:** Allow talking through Wyze cameras / doorbells from UniFi Protect.
- **Implementation Blueprint:**
  - Inspect `go2rtc`'s `audio, sendonly, PCMU/8000` backchannel support on `webrtc/wyze` producers; advertise ONVIF `AudioOutputConfiguration` and RTSP backchannel (`a=sendonly`) when supported by the camera model.

---

### P2 — Months 6–9: Codebase Modularity, Packaging & Operational Polish

#### `P2-1`: Modularize `onvif-bridge/server.py` + Strict CI Linting
- **Goal:** Refactor the 817-line monolith into a clean, maintainable package so multiple agents/contributors can work in parallel without merge conflicts.
- **Target Structure:**
  ```text
  onvif-bridge/
  ├── Dockerfile
  └── onvif_bridge/
      ├── __init__.py
      ├── main.py          # Entrypoint & thread lifecycle
      ├── config.py        # Typed env config + MAC-keyed port registry
      ├── auth.py          # HTTP Basic + WS-Security UsernameToken
      ├── onvif_soap.py    # Device, Media, Events SOAP builders
      ├── ptz.py           # ONVIF PTZ + Wyze PTZ backend + presets
      ├── discovery.py     # UDP multicast WS-Discovery
      ├── watchdog.py      # go2rtc RTSP port guard + WebRTC stall recovery
      ├── dashboard.py     # REST API + UI serving
      ├── ui.py            # Light/Dark HTML/CSS/JS
      └── telemetry.py     # Anonymous 24h heartbeat
  ```
- **CI additions (`.github/workflows/ci.yml`):** Add `ruff check`, `mypy`, and an integration test using `onvif-zeep` (or raw HTTP client) against a live local `ThreadedTCPServer` with a mocked `go2rtc` HTTP server.

#### `P2-2`: Home Assistant OS Add-on & Unraid Community Apps Template
- **Goal:** Make installation one-click for the two largest homelab audiences (Home Assistant OS and Unraid).
- **Files to add:**
  - `home_assistant/` (`repository.json`, `config.yaml`, `Dockerfile`, `DOCS.md`)
  - `unraid/wyze-protect-bridge.xml`
- **Key detail:** Ensure HA OS add-on uses `host_network: true` and `RTSP_PORT=8555` by default so it never clashes with HA's built-in `go2rtc` on `:8554`.

#### `P2-3`: Dashboard v2 — Real-Time Telemetry & Auth Hardening
- **Goal:** Upgrade the `:8080` Dashboard from static config cards to a live operations console.
- **Features:**
  - Live `bytes_recv`, bitrate (Mbps), active consumers (e.g. `UniFi Protect connected`), and uptime per camera card via SSE (`/api/events`).
  - Interactive PTZ presets panel + quick **Restart Stream** button per camera.
  - Session login screen when `ONVIF_AUTH_REQUIRED=true` (plus optional `DASHBOARD_AUTH=true`), and reverse-proxy / HTTPS guide (Nginx, Traefik, Caddy, Tailscale Serve).

#### `P2-4`: Public GHCR Verification & Automated Release Hygiene
- **Goal:** Zero-friction pulls for community users.
- **Checklist:**
  - Confirm `ghcr.io/dmkjr/wyze-protect-bridge` package visibility is **Public**.
  - Pin `IDisposable/docker-wyze-bridge` to a verified version tag once `IDisposable` cuts a release containing the `"urls"` TURN fix (replacing `:edge` in `docker-compose.yml` for reproducible deploys).
  - Add Dependabot for GitHub Actions and Docker base images (`python:3.13-slim`).

---

### P3 — Months 10–12: Ecosystem Expansion & Community Scale

#### `P3-1`: Generic `go2rtc` → UniFi Protect ONVIF Passthrough Mode
- **Goal:** Let users expose **any** camera already in `go2rtc` (Ring-MQTT, Reolink, Amcrest, ESP32-CAM, RTSP feeds) to UniFi Protect & Keystone through the same ONVIF + WS-Discovery bridge.
- **Files:** `onvif-bridge/onvif_bridge/config.py` (support `EXTERNAL_CAMERAS` / `cameras.json` entries pointing to any `go2rtc` stream name).

#### `P3-2`: Privacy-Preserving Compatibility Matrix (Telemetry v2)
- **Goal:** Help the community see which Wyze camera models and firmware versions are working live across installs — while keeping **zero PII**.
- **Design:** Optional `models` tally map in `/ping` (e.g. `{"HL_CAM4": 3, "WYZEC1-JZ": 1}` — still no MACs, names, IPs, or emails; `TELEMETRY=false` opts out completely) displayed as a public model-breakdown chart on `https://wyze-protect-bridge-telemetry.bigdk3.workers.dev/`.

#### `P3-3`: Contributor & AI-Agent Playbook (`AGENTS.md` + `CONTRIBUTING.md`)
- **Goal:** Make the repository effortless for future human contributors and AI coding agents to extend safely.
- **Contents:** Architecture invariants (e.g., never break MAC-to-port stability, always escape SOAP XML & Dashboard HTML, never leak secrets or PII in telemetry), local mock-server test workflow, and release checklist.

---

## 4. Recommended Execution Order for Next Agent Sessions

| Sprint | Ticket(s) | Estimated Effort | Highest User Impact |
|---|---|---|---|
| **Sprint 1** | `P0-1` (Verified Wyze PTZ) + `P0-2` (WebRTC Stall Watchdog) | 1–2 sessions | Physical PTZ in Protect + zero black screens |
| **Sprint 2** | `P0-3` (AAC Audio + Dual-Profile ONVIF) + `P0-4` (Dynamic Fleet Sync) | 1–2 sessions | Unlocks Keystone Smart Audio + adopts all 7+ working cams in 1 click |
| **Sprint 3** | `P1-1` (Keystone Readiness UI) + `P2-1` (Package Refactor + CI) | 1–2 sessions | Clean multi-agent codebase + Keystone slot/health visibility |
| **Sprint 4** | `P1-2` (ONVIF Motion) + `P1-3` (`GW_DBD` Doorbell Duo) | 1–2 sessions | Native motion triggers + doorbell support |
| **Sprint 5** | `P2-2` (HA Add-on / Unraid) + `P2-3` (Dashboard v2) | 2 sessions | Community growth & one-click installs |
