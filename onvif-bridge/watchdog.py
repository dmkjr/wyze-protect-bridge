"""go2rtc RTSP port guard, live stream telemetry collector, and WebRTC stall auto-recovery."""

from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import time
import urllib.parse
import urllib.request
from typing import Any


class StreamWatchdog:
    """Monitors go2rtc streams for stalled WebRTC producers and tracks live health metrics."""

    def __init__(
        self,
        go2rtc_url: str,
        rtsp_port: int = 8555,
        go2rtc_yaml: str = "/wyze-config/go2rtc.yaml",
        check_interval: float = 30.0,
        stall_checks: int = 2,
        audio_aac: bool = True,
        substream: bool = False,
        wyze_bridge_url: str = "http://127.0.0.1:5000",
    ) -> None:
        self.go2rtc_url = go2rtc_url.rstrip("/")
        self.wyze_bridge_url = wyze_bridge_url.rstrip("/")
        self.rtsp_port = rtsp_port
        self.go2rtc_yaml = go2rtc_yaml
        self.check_interval = check_interval
        self.stall_checks = stall_checks
        self.audio_aac = audio_aac
        self.substream = substream
        self._registered_derived: set[str] = set()

        self._lock = threading.Lock()
        self._metrics: dict[str, dict[str, Any]] = {}
        self._prev_bytes: dict[str, int] = {}
        self._prev_ts: dict[str, float] = {}
        self._stall_counts: dict[str, int] = {}
        self._reset_counts: dict[str, int] = {}
        self._last_reset_at: dict[str, float] = {}
        self._resetting: set[str] = set()
        self._producer_urls: dict[str, str] = {}

    def get_metrics(self, cam_name: str) -> dict[str, Any]:
        with self._lock:
            return dict(
                self._metrics.get(
                    cam_name,
                    {
                        "state": "idle",
                        "bytes_recv": 0,
                        "bitrate_kbps": 0.0,
                        "consumers": 0,
                        "protect_connected": False,
                        "format": "",
                        "stalled": False,
                        "resets": self._reset_counts.get(cam_name, 0),
                    },
                )
            )

    def ensure_rtsp_port_once(self) -> bool:
        """Patch go2rtc.yaml from :8554 to self.rtsp_port if RTSP port isn't listening."""
        if self.rtsp_port == 8554:
            return False
        try:
            with socket.create_connection(("127.0.0.1", self.rtsp_port), timeout=2):
                return False
        except OSError:
            pass
        try:
            if os.path.isfile(self.go2rtc_yaml):
                with open(self.go2rtc_yaml, "r", encoding="utf-8") as f:
                    txt = f.read()
                if "listen: :8554" in txt:
                    with open(self.go2rtc_yaml, "w", encoding="utf-8") as f:
                        f.write(txt.replace("listen: :8554", f"listen: :{self.rtsp_port}"))
                    req = urllib.request.Request(
                        f"{self.go2rtc_url}/api/restart", method="POST"
                    )
                    urllib.request.urlopen(req, timeout=5).read()
                    print(
                        f"[rtsp-guard] Patched go2rtc RTSP to :{self.rtsp_port} and restarted",
                        flush=True,
                    )
                    return True
        except Exception as ex:
            print(f"[rtsp-guard] {ex}", flush=True)
        return False

    def reset_stream(self, cam_name: str) -> dict[str, Any]:
        """Replace a known single source without deleting the working registration."""
        with self._lock:
            src = self._producer_urls.get(cam_name)
            if not src or cam_name in self._resetting:
                return {"ok": False, "camera": cam_name, "error": "Source unknown or reset pending"}
            self._resetting.add(cam_name)
            self._last_reset_at[cam_name] = time.monotonic()
        try:
            query = urllib.parse.urlencode({"name": cam_name, "src": src})
            request = urllib.request.Request(f"{self.go2rtc_url}/api/streams?{query}", method="PUT")
            with urllib.request.urlopen(request, timeout=5) as response:
                response.read()
            with self._lock:
                resets = self._reset_counts.get(cam_name, 0) + 1
                self._reset_counts[cam_name] = resets
                self._stall_counts[cam_name] = 0
                self._prev_bytes.pop(cam_name, None)
            return {"ok": True, "camera": cam_name, "resets": resets}
        except (OSError, ValueError, http.client.HTTPException) as exc:
            # The request URL can contain private credentials.
            print(f"[watchdog] Stream refresh failed ({type(exc).__name__})", flush=True)
            return {"ok": False, "camera": cam_name, "error": "Stream refresh failed"}
        finally:
            with self._lock:
                self._resetting.discard(cam_name)

    def inspect_streams_payload(self, streams: dict[str, Any], now: float | None = None) -> list[str]:
        """Process go2rtc /api/streams JSON, update metrics, and return list of cameras to reset."""
        ts = time.monotonic() if now is None else now
        to_reset: list[str] = []

        with self._lock:
            for missing in self._metrics.keys() - streams.keys():
                self._metrics.pop(missing)
                self._producer_urls.pop(missing, None)
                self._prev_bytes.pop(missing, None)
                self._stall_counts.pop(missing, None)
            for name, info in streams.items():
                if not isinstance(info, dict):
                    self._metrics.pop(name, None)
                    self._producer_urls.pop(name, None)
                    continue
                producers = info.get("producers") or []
                consumers = info.get("consumers") or []
                bytes_recv = sum(int(p.get("bytes_recv") or 0) for p in producers if isinstance(p, dict))
                fmt = next(
                    (str(p.get("format_name") or "") for p in producers if isinstance(p, dict) and p.get("format_name")),
                    "",
                )
                # Active WebRTC producers expose a temporary signaling URL.
                # Never replay that URL or flatten a multi-source stream.
                source = producers[0] if len(producers) == 1 else None
                url = str(source.get("url") or "") if isinstance(source, dict) else ""
                if url.startswith(("webrtc:http://", "webrtc:https://", "wyze://")):
                    self._producer_urls[name] = url
                elif not (url.startswith("wss://") and "webrtc" in fmt.lower()):
                    self._producer_urls.pop(name, None)

                protect_conn = any(
                    isinstance(c, dict) and "ui.com" in str(c.get("user_agent") or "").lower()
                    for c in consumers
                )
                active_webrtc = any(
                    isinstance(p, dict) and "webrtc" in str(p.get("format_name") or "").lower()
                    for p in producers
                )

                prev = self._prev_bytes.get(name, -1)
                prev_ts = self._prev_ts.get(name, 0.0)
                self._prev_bytes[name] = bytes_recv
                self._prev_ts[name] = ts

                bitrate_kbps = 0.0
                if prev >= 0 and prev_ts > 0.0 and ts > prev_ts and bytes_recv > prev:
                    bitrate_kbps = round(((bytes_recv - prev) * 8.0) / ((ts - prev_ts) * 1000.0), 1)

                stalled = False
                if consumers and (active_webrtc or name.endswith("_protect")) and (bytes_recv == 0 or bytes_recv == prev):
                    self._stall_counts[name] = self._stall_counts.get(name, 0) + 1
                    if self._stall_counts[name] >= self.stall_checks:
                        stalled = True
                        resets = self._reset_counts.get(name, 0)
                        backoff = min(300.0, 60.0 * (2 ** min(resets, 3)))
                        if active_webrtc and (ts - self._last_reset_at.get(name, 0.0)) >= backoff:
                            to_reset.append(name)
                else:
                    self._stall_counts[name] = 0

                if stalled:
                    state = "stalled"
                elif consumers and bytes_recv > 0 and bytes_recv != prev:
                    state = "streaming"
                elif consumers:
                    state = "connecting"
                else:
                    state = "idle"

                self._metrics[name] = {
                    "state": state,
                    "bytes_recv": bytes_recv,
                    "bitrate_kbps": bitrate_kbps,
                    "consumers": len(consumers),
                    "protect_connected": protect_conn,
                    "format": fmt,
                    "stalled": stalled,
                    "resets": self._reset_counts.get(name, 0),
                }

        return to_reset

    def set_camera_stream(self, cam_name: str, action: str) -> dict[str, Any]:
        """Stop/start the engine's producer pull for a camera via wyze-bridge."""
        path = f"/api/cameras/{urllib.parse.quote(cam_name, safe='')}/stream"
        body = json.dumps({"action": action}).encode("utf-8")
        try:
            req = urllib.request.Request(
                f"{self.wyze_bridge_url}{path}", data=body, method="POST"
            )
            req.add_header("Content-Type", "application/json")
            with urllib.request.urlopen(req, timeout=10) as response:
                response.read()
        except Exception as ex:
            return {"ok": False, "camera": cam_name, "error": f"{type(ex).__name__}: {ex}"}
        return {"ok": True, "camera": cam_name, "action": action}

    def ensure_external_streams(
        self, ext_cams: list[dict[str, Any]], existing_streams: dict[str, Any] | None = None
    ) -> None:
        """Register external RTSP/go2rtc camera sources in go2rtc when `src` is provided."""
        existing = existing_streams or {}
        for cam in ext_cams:
            name = str(cam.get("name") or "").strip()
            src = str(cam.get("src") or "").strip()
            if name and src and name not in existing:
                self._put_stream(name, src)

    def ensure_protect_streams(self, cam_names: list[str], existing_streams: dict[str, Any] | None = None) -> None:
        """Ensure <cam>_protect (H264 copy + AAC audio) and optional <cam>_sub exist in go2rtc."""
        existing = existing_streams or {}
        for cam_name in cam_names:
            if self.audio_aac:
                target = f"{cam_name}_protect"
                if target not in existing:
                    src = f"ffmpeg:{cam_name}#video=copy#audio=aac"
                    self._put_stream(target, src)
            if self.substream:
                sub_target = f"{cam_name}_sub"
                if sub_target not in existing:
                    src = f"ffmpeg:{cam_name}#video=h264#width=640" + ("#audio=aac" if self.audio_aac else "")
                    self._put_stream(sub_target, src)

    def _put_stream(self, name: str, src: str) -> None:
        try:
            url = (
                f"{self.go2rtc_url}/api/streams"
                f"?name={urllib.parse.quote(name)}"
                f"&src={urllib.parse.quote(src, safe='')}"
            )
            req = urllib.request.Request(url, method="PUT")
            urllib.request.urlopen(req, timeout=5).read()
            self._registered_derived.add(name)
        except Exception as ex:
            print(f"[watchdog] Stream registration failed ({type(ex).__name__})", flush=True)

    def poll_once(self, enabled_cams: list[str] | None = None) -> None:
        self.ensure_rtsp_port_once()
        try:
            with urllib.request.urlopen(f"{self.go2rtc_url}/api/streams", timeout=5) as r:
                streams = json.loads(r.read().decode("utf-8"))
            if isinstance(streams, dict):
                if enabled_cams:
                    self.ensure_protect_streams(enabled_cams, streams)
                for cam_name in self.inspect_streams_payload(streams):
                    self.reset_stream(cam_name)
            else:
                raise ValueError("Unexpected stream inventory")
        except Exception as exc:
            with self._lock:
                for metrics in self._metrics.values():
                    metrics.update(state="unknown", stalled=False, protect_connected=False, bitrate_kbps=0.0)
                self._producer_urls.clear()
            print(f"[watchdog] Stream poll failed ({type(exc).__name__})", flush=True)

    def run_forever(self, get_enabled_cams: Any = None) -> None:
        while True:
            cams = get_enabled_cams() if callable(get_enabled_cams) else None
            self.poll_once(cams)
            time.sleep(self.check_interval)
