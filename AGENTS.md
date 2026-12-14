# AGENTS.md — Contributor & AI-Agent Playbook

This file documents the core architecture, invariants, and verification workflow for human contributors and AI coding agents working on **Wyze Protect Bridge**.

## Repository Layout
- `onvif-bridge/server.py` — Main ONVIF SOAP + WS-Discovery + Dashboard HTTP server entrypoint.
- `onvif-bridge/registry.py` — Deterministic MAC-keyed port registry (`onvif-registry.json`), dynamic `wyze-bridge` sync, and `EXTERNAL_CAMERAS` generic `go2rtc` passthrough.
- `onvif-bridge/ptz.py` — ONVIF PTZ controller, rate-limit debouncing, Wyze Cloud API dispatch, and persistent presets (`ptz-presets.json`).
- `onvif-bridge/watchdog.py` — `go2rtc` RTSP port guard, AAC/substream/external stream auto-registration, and WebRTC stall auto-recovery.
- `onvif-bridge/events.py` — ONVIF PullPoint `EventService` for motion (`CellMotionDetector/Motion`) and doorbell (`DigitalInput`) notifications.
- `onvif-bridge/ui.py` — Zero-dependency Light/Dark Web Dashboard HTML/CSS/JS.
- `tests/test_onvif_bridge.py` — Unit & local live-HTTP integration test suite.
- `home_assistant/` & `unraid/` — Home Assistant OS add-on and Unraid Community Applications template.
- `telemetry-worker/` — Open-source Cloudflare Worker for anonymous install/camera counts.
- `docs/ROADMAP.md` — Prioritized technical roadmap.

## Non-Negotiable Invariants
1. **Zero-Dependency Python 3.13 Stdlib Runtime:** Keep `onvif-bridge/` free of third-party pip dependencies so Docker images stay tiny, fast, and auditable.
2. **MAC-to-Port Stability:** Never change an already-persisted `MAC -> port` assignment in `onvif-registry.json`; UniFi Protect binds adopted third-party cameras to `IP:PORT`.
3. **Security & Escaping:**
   - Escape all untrusted/camera metadata in ONVIF SOAP & WS-Discovery XML with `xml.sax.saxutils.escape`.
   - Escape all dynamic values in `ui.py` with `esc()` and use delegated event listeners (never inline `onclick="..."`).
   - Enforce `MAX_BODY_BYTES` (`64 KB`) on all `POST` handlers and constant-time `hmac.compare_digest` for credentials.
   - Never expose `ONVIF_PASS` in `/api/status` or logs.
4. **Strict Telemetry Privacy:** Telemetry MUST only ever send `{ "install_id": "<random-uuid>", "version": "<semver>", "cameras": <int> }`. Never collect IPs, MACs, camera names, emails, or credentials, and always honor `TELEMETRY=false`.
5. **No Personal Data in Git:** Never commit real LAN IPs, real Wyze camera MACs, or API keys. Use RFC 5737 / placeholder fixtures (`192.168.1.50`, `AA11BB22CC33`).

## Local Verification Commands
```bash
python3 -m compileall -f -q onvif-bridge/ tests/
python3 -m unittest discover -s tests -v
```
All tests and syntax checks must pass before opening a PR or cutting a release tag (`vX.Y.Z`).
