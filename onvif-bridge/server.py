"""Wyze Protect Bridge — ONVIF + PTZ + WS-Discovery server for UniFi Protect & Keystone."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import http.client
import http.server
import ipaddress
import json
import math
import os
import socket
import socketserver
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from events import EventManager
from pan3 import Motor, MotorError
from ptz import PtzController
from registry import CameraRegistry
from ui import DASHBOARD_HTML
from wake import WAKE_MODELS, wake_wyze_camera
from watchdog import StreamWatchdog

HOST_IP = os.getenv("HOST_IP", "127.0.0.1")
RTSP_PORT = int(os.getenv("RTSP_PORT", "8555"))
DASHBOARD_PORT = int(os.getenv("DASHBOARD_PORT", "8080"))
GO2RTC_URL = os.getenv("GO2RTC_URL", "http://127.0.0.1:1984").rstrip("/")
WYZE_BRIDGE_URL = os.getenv("WYZE_BRIDGE_URL", "http://127.0.0.1:5000").rstrip("/")
GO2RTC_YAML = os.getenv("GO2RTC_YAML", "/wyze-config/go2rtc.yaml")
PTZ_URL = os.getenv("PTZ_BRIDGE_URL", "").rstrip("/") or WYZE_BRIDGE_URL
STATE_JSON = os.getenv("STATE_JSON", "/wyze-config/wyze-bridge.state.json")
REGISTRY_FILE = os.getenv("ONVIF_REGISTRY_FILE", "/wyze-config/onvif-registry.json")
ONVIF_USER = os.getenv("ONVIF_USER", "wyze")
ONVIF_PASS = os.getenv("ONVIF_PASS", "wyze1234")
ONVIF_AUTH_REQUIRED = os.getenv("ONVIF_AUTH_REQUIRED", "false").lower() == "true"
ONVIF_BASE_PORT = int(os.getenv("ONVIF_BASE_PORT", "8001"))
WS_DISCOVERY_ENABLED = os.getenv("WS_DISCOVERY", "true").lower() != "false"
ONVIF_EVENTS_ENABLED = os.getenv("ONVIF_EVENTS", "true").lower() != "false"
PROTECT_AUDIO_AAC = os.getenv("PROTECT_AUDIO_AAC", "true").lower() != "false"
PROTECT_SUBSTREAM = os.getenv("PROTECT_SUBSTREAM", "false").lower() == "true"
PROTECT_TWO_WAY_AUDIO = os.getenv("PROTECT_TWO_WAY_AUDIO", "false").lower() == "true"
KEYSTONE_URL = os.getenv("KEYSTONE_URL", "").rstrip("/")
TELEMETRY_ENABLED = os.getenv("TELEMETRY", "true").lower() != "false"
TELEMETRY_URL = os.getenv(
    "TELEMETRY_URL",
    "https://wyze-protect-bridge-telemetry.bigdk3.workers.dev/ping",
).strip()
TELEMETRY_ID_FILE = os.getenv("TELEMETRY_ID_FILE", "/wyze-config/.telemetry_id")
APP_VERSION = os.getenv("APP_VERSION", "2.1.0")

CAMERA_ALLOWLIST = {
    c.strip().lower()
    for c in os.getenv("ONVIF_INCLUDE_CAMERAS", "").split(",")
    if c.strip()
}

PTZ_CTRL = PtzController(state_json=STATE_JSON)
WATCHDOG = StreamWatchdog(
    go2rtc_url=GO2RTC_URL,
    rtsp_port=RTSP_PORT,
    go2rtc_yaml=GO2RTC_YAML,
    audio_aac=PROTECT_AUDIO_AAC,
    substream=PROTECT_SUBSTREAM,
    wyze_bridge_url=WYZE_BRIDGE_URL,
)
REGISTRY = CameraRegistry(
    registry_file=REGISTRY_FILE,
    base_port=ONVIF_BASE_PORT,
    allowlist=CAMERA_ALLOWLIST,
)
EVENTS = EventManager()
_KEYSTONE_CACHE: dict[str, Any] = {"ts": 0.0, "reachable": False}
_ACTIVE_LISTENERS: dict[str, ThreadedTCPServer] = {}
_LISTENER_LOCK = threading.Lock()


def check_keystone_status() -> dict[str, Any]:
    """Return cached Keystone reachability & AI Port slot budget info."""
    if not KEYSTONE_URL:
        return {"configured": False, "url": "", "reachable": False, "ai_port_slot_limit": 10}
    now = time.monotonic()
    try:
        parts = urllib.parse.urlsplit(KEYSTONE_URL)
        hostname = parts.hostname if parts.scheme in ("http", "https") else ""
    except ValueError:
        hostname = ""
    if not hostname:
        return {"configured": True, "url": "", "reachable": False, "ai_port_slot_limit": 10}
    if not _KEYSTONE_CACHE["ts"] or now - float(_KEYSTONE_CACHE["ts"]) > 30.0:
        reachable = False
        try:
            with urllib.request.urlopen(KEYSTONE_URL, timeout=2) as r:
                reachable = 200 <= r.status < 300
        except urllib.error.HTTPError as he:
            he.close()
            reachable = False
        except Exception:
            reachable = False
        _KEYSTONE_CACHE["ts"] = now
        _KEYSTONE_CACHE["reachable"] = reachable
    return {
        "configured": True,
        "url": hostname,
        "reachable": bool(_KEYSTONE_CACHE["reachable"]),
        "ai_port_slot_limit": 10,
    }


def compute_keystone_readiness(cam: dict[str, Any], health: dict[str, Any], endpoint=None) -> dict[str, Any]:
    """Compute per-camera Keystone AI Port readiness checks."""
    onvif_enabled = bool(cam.get("enabled", True))
    audio_aac = bool(PROTECT_AUDIO_AAC)
    events_on = bool(ONVIF_EVENTS_ENABLED)
    streaming = health.get("relay_state", health.get("state")) == "streaming"
    healthy = streaming and not health.get("stalled") and health.get("state") == "streaming"
    checks = {
        "onvif_enabled": onvif_enabled,
        "audio_aac": audio_aac,
        "events_enabled": events_on,
        "stream_healthy": healthy,
    }
    if endpoint and endpoint.get("configured"):
        checks["keystone_reachable"] = bool(endpoint.get("reachable"))
    score = sum(1 for v in checks.values() if v)
    return {
        "ready": all(checks.values()),
        "score": score,
        "max_score": len(checks),
        "checks": checks,
    }


def get_rtsp_uri(cam_name: str, sub: bool = False, *, host: str | None = None) -> str:
    """Return the UniFi Protect RTSP URI for a camera (AAC-transcoded by default)."""
    if sub and PROTECT_SUBSTREAM:
        return f"rtsp://{host or HOST_IP}:{RTSP_PORT}/{cam_name}_sub"
    if PROTECT_AUDIO_AAC:
        return f"rtsp://{host or HOST_IP}:{RTSP_PORT}/{cam_name}_protect"
    return f"rtsp://{host or HOST_IP}:{RTSP_PORT}/{cam_name}?video=h264"


def get_combined_health(cam_name: str) -> dict[str, Any]:
    """Merge base stream health with <cam>_protect derived stream health."""
    base = WATCHDOG.get_metrics(cam_name)
    if not PROTECT_AUDIO_AAC:
        return base
    derived = WATCHDOG.get_metrics(f"{cam_name}_protect")
    merged = dict(base)
    merged["relay_state"] = derived["state"]
    if derived["stalled"]:
        merged.update(state="stalled", stalled=True)
    if derived["state"] == "streaming":
        merged["bitrate_kbps"] = derived["bitrate_kbps"]
    if derived["state"] == "unknown":
        merged["state"] = "unknown"
    merged["protect_connected"] = bool(
        base.get("protect_connected") or derived.get("protect_connected")
    )
    merged["consumers"] = max(
        int(base.get("consumers") or 0), int(derived.get("consumers") or 0)
    )
    return merged

MAX_BODY_BYTES = 64 * 1024

PTZ_MODELS = {"WYZECP1_JEF", "HL_PAN2", "HL_PAN3", "HL_PAN4", "HL_PANP", "ME_WCO3"}
MODEL_RESOLUTIONS = {
    "HL_CAM4": (2560, 1440),
    "HL_PAN3": (1920, 1440),
    "HL_CAM3P": (2560, 1440),
    "HL_DB2": (2048, 1536),
}

WSSE_NS = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
WSU_NS = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
SOAP_NS = "http://www.w3.org/2003/05/soap-envelope"
TT_NS = "http://www.onvif.org/ver10/schema"


def format_mac(mac: str) -> str:
    clean = mac.replace(":", "").replace("-", "").upper()
    if len(clean) == 12:
        return ":".join(clean[i : i + 2] for i in range(0, 12, 2))
    return mac


def camera_enabled(cam: dict[str, Any] | None) -> bool:
    """True unless the camera is explicitly disabled in the registry."""
    return bool(cam is not None and cam.get("enabled", True))


def verify_wsse_or_basic(
    headers: Any, root: ET.Element | None, expected_user: str, expected_pass: str
) -> bool:
    """Verify either HTTP Basic Auth or ONVIF WS-Security UsernameToken."""
    if not ONVIF_AUTH_REQUIRED:
        return True

    auth_hdr = headers.get("Authorization", "") if headers else ""
    if auth_hdr.startswith("Basic "):
        try:
            decoded = base64.b64decode(auth_hdr[6:].strip()).decode("utf-8")
            user, _, pwd = decoded.partition(":")
            if hmac.compare_digest(user, expected_user) and hmac.compare_digest(
                pwd, expected_pass
            ):
                return True
        except (binascii.Error, UnicodeDecodeError, ValueError):
            pass

    if root is not None:
        token = root.find(f".//{{{WSSE_NS}}}UsernameToken")
        if token is not None:
            user = token.findtext(f"{{{WSSE_NS}}}Username") or ""
            pwd = token.findtext(f"{{{WSSE_NS}}}Password") or ""
            nonce = token.findtext(f"{{{WSSE_NS}}}Nonce") or ""
            created = token.findtext(f"{{{WSU_NS}}}Created") or ""
            if hmac.compare_digest(user, expected_user):
                if nonce and created:
                    try:
                        raw_nonce = base64.b64decode(nonce, validate=True)
                        digest = base64.b64encode(
                            hashlib.sha1(
                                raw_nonce
                                + created.encode("utf-8")
                                + expected_pass.encode("utf-8")
                            ).digest()
                        ).decode("utf-8")
                        if hmac.compare_digest(digest, pwd):
                            return True
                    except (binascii.Error, ValueError):
                        pass
                elif hmac.compare_digest(pwd, expected_pass):
                    return True
    return False


def load_cameras_from_config() -> list[dict[str, Any]]:
    """Load camera list from ONVIF_CAMERAS env, cameras.json, or auto-discover from wyze-bridge."""
    raw_env = os.getenv("ONVIF_CAMERAS", "").strip()
    if raw_env:
        return json.loads(raw_env)

    cfg_file = os.getenv("ONVIF_CAMERAS_FILE", "/config/cameras.json")
    if os.path.isfile(cfg_file):
        with open(cfg_file, "r", encoding="utf-8") as f:
            return json.load(f)

    # Auto-discover from wyze-bridge /api/cameras. The engine answers 200 with
    # an empty list while its own Wyze cloud discovery is still running, so an
    # empty result must also be retried (not just connection errors).
    for attempt in range(1, 31):
        try:
            with urllib.request.urlopen(f"{WYZE_BRIDGE_URL}/api/cameras", timeout=5) as r:
                raw_cams = json.loads(r.read().decode("utf-8"))
            cams: list[dict[str, Any]] = []
            port = ONVIF_BASE_PORT
            for c in sorted(raw_cams, key=lambda x: x.get("name", "")):
                name = c.get("name", "")
                if not name:
                    continue
                if CAMERA_ALLOWLIST and name.lower() not in CAMERA_ALLOWLIST:
                    continue
                model = c.get("model", "WYZE")
                w, h = MODEL_RESOLUTIONS.get(model, (1920, 1080))
                cams.append(
                    {
                        "name": name,
                        "nickname": c.get("nickname") or name,
                        "mac": c.get("mac") or f"00000000{port:04X}",
                        "model": model,
                        "fw": c.get("fw_version") or "1.0.0",
                        "port": port,
                        "width": w,
                        "height": h,
                        "ptz": model in PTZ_MODELS,
                    }
                )
                port += 1
            if cams:
                return cams
            print(
                f"[discover] Engine reachable but 0 cameras yet ({attempt}/30); "
                "Wyze discovery may still be running",
                flush=True,
            )
        except Exception as ex:
            print(
                f"[discover] Waiting for wyze-bridge at {WYZE_BRIDGE_URL} ({attempt}/30): {ex}",
                flush=True,
            )
        time.sleep(3)
    return []


def ensure_go2rtc_rtsp_port() -> None:
    """Keep wyze-bridge go2rtc listening on RTSP_PORT (avoids :8554 conflicts with HA)."""
    if RTSP_PORT == 8554:
        return
    while True:
        try:
            with socket.create_connection(("127.0.0.1", RTSP_PORT), timeout=2):
                pass
        except OSError:
            try:
                if os.path.isfile(GO2RTC_YAML):
                    with open(GO2RTC_YAML, "r", encoding="utf-8") as f:
                        txt = f.read()
                    if "listen: :8554" in txt:
                        with open(GO2RTC_YAML, "w", encoding="utf-8") as f:
                            f.write(txt.replace("listen: :8554", f"listen: :{RTSP_PORT}"))
                        req = urllib.request.Request(
                            f"{GO2RTC_URL}/api/restart", method="POST"
                        )
                        urllib.request.urlopen(req, timeout=5).read()
                        print(
                            f"[rtsp-guard] Patched go2rtc RTSP to :{RTSP_PORT} and restarted",
                            flush=True,
                        )
            except Exception as ex:
                print(f"[rtsp-guard] {ex}", flush=True)
        time.sleep(15)


class PTZError(Exception):
    """Safe to return to clients. Never forward upstream response bodies."""


def ptz_request(path: str, command: dict | None = None):
    data = json.dumps(command).encode() if command else None
    req = urllib.request.Request(
        PTZ_URL + "/api/cameras" + path, data=data,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            return json.loads(resp.read(256 * 1024))
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code == 501:
            raise PTZError("PTZ unavailable on this transport. Check TUTK support.") from exc
        raise PTZError(f"PTZ upstream HTTP {exc.code}") from exc
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise PTZError("PTZ bridge unavailable or invalid response") from exc


PAN3_CAMERAS = {n.strip() for n in os.getenv("PAN3_DIRECT_CAMERAS", "").split(",") if n.strip()}
PAN3_1080P = {n.strip() for n in os.getenv("PAN3_1080P", "").split(",") if n.strip()}
PAN3_INVERT_PTZ = {n.strip() for n in os.getenv("PAN3_INVERT_PTZ", "").split(",") if n.strip()}
PTZ_DASHBOARD_IP = os.getenv("PTZ_DASHBOARD_IP", "")
PTZ_CONTROLLER = os.getenv("PTZ_CONTROLLER_IP", "")
PROTECT_DISCOVERY_CAMERA = os.getenv("PROTECT_DISCOVERY_CAMERA", "").strip()



def camera_ips(setting: str) -> dict[str, str]:
    """Local camera addresses keyed by hardware identity, independent of fleet order."""
    if not setting.strip():
        return {}
    if not PTZ_CONTROLLER or not PROTECT_DISCOVERY_CAMERA:
        raise ValueError("Set a controller and primary camera before assigning aliases")
    lan = ipaddress.IPv4Network(f"{HOST_IP}/24", strict=False)
    used = {lan.network_address, lan.broadcast_address, ipaddress.IPv4Address(HOST_IP),
            ipaddress.IPv4Address(PTZ_CONTROLLER)}
    result = {}
    for entry in setting.split(","):
        mac, _, addr = entry.strip().partition("=")
        mac = mac.strip().replace(":", "").upper()
        ip = ipaddress.IPv4Address(addr.strip())
        if (len(mac) != 12 or any(c not in "0123456789ABCDEF" for c in mac)
                or mac in result or ip in used or ip not in lan or ip.is_loopback or ip.is_multicast):
            raise ValueError("Invalid or conflicting Protect camera address")
        result[mac] = str(ip)
        used.add(ip)
    return result


CAMERA_IPS = camera_ips(os.getenv("PROTECT_CAMERA_IPS", ""))
DISCOVERY_READY = threading.Event()


def auto_policy(path):
    if not path:
        return {}
    with open(path, encoding="utf-8") as f:
        policy = json.load(f)
    if (not WS_DISCOVERY_ENABLED or not PROTECT_DISCOVERY_CAMERA or not PTZ_CONTROLLER
            or (policy["primary"], policy["controller"], policy["rtsp"]) != (HOST_IP, PTZ_CONTROLLER, RTSP_PORT)
            or set(policy["ports"]).intersection(CAMERA_IPS)
            or set(policy["ports"].values()).intersection(policy["protected"])
            or len(set(policy["ports"].values())) != len(policy["ports"])):
        raise ValueError("Invalid automatic camera policy")
    return policy


AUTO_POLICY = auto_policy(os.getenv("PROTECT_AUTO_FILE"))
AUTO_ADDRESSES = {}
TOGGLE_LOCK = threading.Lock()


def managed(cam):
    if not AUTO_POLICY or cam["name"] == PROTECT_DISCOVERY_CAMERA:
        return False
    mac = format_mac(cam["mac"]).replace(":", "")
    return mac not in CAMERA_IPS and AUTO_POLICY["ports"].get(mac) == cam["port"]


def requesting_lease(cam):
    return managed(cam) and (cam["port"] in AUTO_POLICY["bootstrap"] or REGISTRY.lease_requested(cam))


def lease_address(port):
    # Linux SIOCGIFADDR, host network only. No subprocess or network privileges.
    import fcntl

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            name = f"wyzecam{port}".encode("ascii")
            raw = fcntl.ioctl(probe, 0x8915, struct.pack("256s", name))
            addr = ipaddress.IPv4Address(raw[20:24])
    except OSError:
        return None
    lan = ipaddress.IPv4Network(f"{HOST_IP}/24", strict=False)
    if (addr not in lan or addr in (lan.network_address, lan.broadcast_address)
            or str(addr) in (HOST_IP, PTZ_CONTROLLER, *CAMERA_IPS.values())):
        return None
    return str(addr)


def camera_host(cam):
    if cam["name"] == PROTECT_DISCOVERY_CAMERA:
        return HOST_IP
    if requesting_lease(cam):
        return AUTO_ADDRESSES.get(cam["port"])
    return CAMERA_IPS.get(format_mac(cam["mac"]).replace(":", ""), HOST_IP)


def toggle_allowed(source, headers):
    if not AUTO_POLICY:
        return True
    origin = headers.get("Origin")
    return bool((ONVIF_AUTH_REQUIRED or (PTZ_DASHBOARD_IP and source == PTZ_DASHBOARD_IP))
                and headers.get("Content-Type", "").split(";", 1)[0].strip().lower() == "application/json"
                and ((ONVIF_AUTH_REQUIRED and not origin) or
                     (origin == f"http://{HOST_IP}:{DASHBOARD_PORT}"
                      and headers.get("Host") == f"{HOST_IP}:{DASHBOARD_PORT}")))


def adoption_records():
    # Optional operator attestation, never inferred from a viewer or relay.
    path = os.getenv("PROTECT_ADOPTIONS_FILE")
    if not path or not PTZ_CONTROLLER:
        return {}
    try:
        with open(path, "rb") as f:
            data = json.loads(f.read(65537))
        if isinstance(data, dict) and data.get("controller") == PTZ_CONTROLLER:
            records = data.get("cameras")
            if isinstance(records, dict):
                return records
    except (OSError, ValueError):
        return {}
    return {}


def adoption_date(cam, records):
    record = records.get(format_mac(cam["mac"]))
    if not isinstance(record, dict) or record.get("endpoint") != f"{camera_host(cam)}:{cam['port']}":
        return None
    try:
        return datetime.strptime(record["verified"], "%Y-%m-%d").date().isoformat()
    except (ValueError, KeyError, TypeError):
        return None


PAN3_KEEP_WARM = PAN3_CAMERAS.intersection(
    n.strip() for n in os.getenv("PAN3_KEEP_WARM_CAMERAS", "").split(",") if n.strip()
)
MOTORS: dict[str, Motor] = {}
PTZ_LOCKS: dict[str, threading.Lock] = {}


def motor_access(cam, source):
    return cam["name"] not in PAN3_CAMERAS or ONVIF_AUTH_REQUIRED or source == PTZ_CONTROLLER


def dashboard_motor_access(cam, source, headers):
    if motor_access(cam, source):
        return True
    # A dashboard workstation must never acquire SOAP control rights.
    return bool(
        PTZ_DASHBOARD_IP and source == PTZ_DASHBOARD_IP
        and headers.get("Origin") == f"http://{HOST_IP}:{DASHBOARD_PORT}"
        and headers.get("Host") == f"{HOST_IP}:{DASHBOARD_PORT}"
        and headers.get("Content-Type", "").split(";", 1)[0].strip().lower() == "application/json"
    )


def ptz_path(cam: dict) -> str:
    name = cam["name"]
    if not name or name in (".", ".."):
        raise PTZError("Invalid camera")
    if name in PAN3_CAMERAS:
        if cam["model"] != "HL_PAN3" or not cam.get("mac"):
            raise PTZError("Direct control requires a Pan V3")
        if MOTORS.setdefault(name, Motor(cam["mac"])).mac != cam["mac"]:
            raise PTZError("Camera identity changed")
        return "direct"
    if PTZ_URL != WYZE_BRIDGE_URL:
        # Separate control and video inventories can reuse the same nickname.
        inventory = ptz_request("")
        if not isinstance(inventory, list):
            raise PTZError("Invalid control inventory")
        matches = [c for c in inventory if isinstance(c, dict) and c.get("name") == name]
        if len(matches) != 1 or not matches[0].get("mac") or (
            format_mac(str(matches[0]["mac"])) != format_mac(cam["mac"])
        ):
            raise PTZError("Control camera identity mismatch")
    return "/" + urllib.parse.quote(name, safe="") + "/ptz"


def ptz_call(path: str, name: str, command: dict | None = None) -> dict:
    if path == "direct":
        try:
            return {"position": MOTORS[name].call(command)}
        except MotorError as exc:
            raise PTZError(str(exc)) from exc
    reply = ptz_request(path, command)
    if not isinstance(reply, dict) or reply.get("status") != "ok" or reply.get("camera") != name:
        raise PTZError("PTZ command was not acknowledged")
    return reply


def position(path: str, name: str) -> tuple[int, int]:
    pos = ptz_call(path, name).get("position")
    if isinstance(pos, dict):
        h, v = pos.get("horizontal"), pos.get("vertical")
        if type(h) is int and type(v) is int and 0 <= h <= 359 and 0 <= v <= 180:
            return h, v
    raise PTZError("Invalid camera position")


def axis(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise PTZError("Invalid PTZ vector") from exc
    if not math.isfinite(number) or abs(number) > 1:
        raise PTZError("Invalid PTZ vector")
    return number


def camera_resolution(cam):
    width, height = int(cam.get("width", 1920)), int(cam.get("height", 1080))
    if cam["name"] in PAN3_1080P and cam["model"] == "HL_PAN3" and (width, height) == (1920, 1440):
        return 1920, 1080
    return width, height


def ptz_sign(name: str) -> int:
    """Map between view and motor axes. Stored presets stay in motor coordinates."""
    return -1 if name in PAN3_CAMERAS and name in PAN3_INVERT_PTZ else 1


def view_presets(name: str) -> list[dict]:
    sign = ptz_sign(name)
    return [
        {**p, "pan": sign * p["pan"], "tilt": sign * p["tilt"]}
        for p in PTZ_CTRL.get_presets(name)
    ]


_PTZ_PENDING: dict[str, threading.Event] = {}
_PTZ_GUARD = threading.Lock()


def replace_motion(name: str) -> threading.Event:
    """Cancel any older sample before waiting on the camera's I/O lock."""
    current = threading.Event()
    with _PTZ_GUARD:
        previous = _PTZ_PENDING.get(name)
        if previous is not None:
            previous.set()
        _PTZ_PENDING[name] = current
    return current


def joystick_step(cam, x, y, cancelled, deadline, *, initial=False):
    name = cam["name"]
    path = ptz_path(cam)
    h, v = position(path, name)
    if cancelled.is_set() or time.monotonic() >= deadline:
        return False
    sign = ptz_sign(name)
    # A light joystick deflection must still produce a nonzero motor step.
    def step(value):
        return int(math.copysign(max(1, round(6 * abs(value))), value)) if value else 0

    # Short Protect pans below six degrees can be acknowledged without visible
    # movement. Boost only the first normal press, keeping fine input and repeats.
    pan_step = step(x)
    if initial and abs(x) >= 0.25:
        pan_step = 6 if x > 0 else -6
    target_h = max(0, min(359, h - sign * pan_step))
    target_v = max(0, min(180, v - sign * step(y)))
    if (h, v) == (target_h, target_v):
        return False
    ptz_call(path, name, {"action": "goto", "horizontal": target_h, "vertical": target_v})
    return True


def repeat_joystick(cam, x, y, cancelled, deadline, lock):
    # The camera receives bounded positions only, never an open-ended motor run.
    for _ in range(3):
        if cancelled.wait(0.32) or time.monotonic() >= deadline:
            return
        with lock:
            if cancelled.is_set() or time.monotonic() >= deadline:
                return
            try:
                if not joystick_step(cam, x, y, cancelled, deadline):
                    return
            except PTZError:
                print("[ptz] Stopped joystick repeat after motor error", flush=True)
                return


def continuous_move(cam, pan, tilt, timeout):
    x, y = axis(pan), axis(tilt)
    name = cam["name"]
    if name not in PAN3_CAMERAS or not (x or y):
        send_wyze_ptz(cam, x, y)
        return
    duration = 1.5
    if timeout:
        timeout = timeout.strip()
        if not timeout.startswith("PT") or not timeout.endswith("S"):
            raise PTZError("Invalid PTZ timeout")
        try:
            seconds = float(timeout[2:-1])
        except ValueError as exc:
            raise PTZError("Invalid PTZ timeout") from exc
        if not math.isfinite(seconds) or seconds <= 0:
            raise PTZError("Invalid PTZ timeout")
        duration = min(duration, seconds)
    cancelled = replace_motion(name)
    lock = PTZ_LOCKS.setdefault(name, threading.Lock())
    with lock:
        if cancelled.is_set():
            return
        # Time the repeat window from the first command. A cold connection can
        # take longer. The cancellation check after position() still honors Stop.
        if joystick_step(cam, x, y, cancelled, math.inf, initial=True):
            deadline = time.monotonic() + duration
            threading.Thread(target=repeat_joystick, args=(cam, x, y, cancelled, deadline, lock),
                             daemon=True).start()


def send_wyze_ptz(cam: dict, pan, tilt, home: bool = False) -> None:
    direct = cam["name"] in PAN3_CAMERAS
    lock = PTZ_LOCKS.setdefault(cam["name"], threading.Lock())
    stopping = not home and not axis(pan) and not axis(tilt)
    # Stop must cancel an in-flight position read before waiting for the motor.
    # A rejected busy click must never cancel the Stop waiting behind that read.
    cancelled = replace_motion(cam["name"]) if direct and stopping else None
    if not lock.acquire(timeout=7 if stopping else 0):
        raise PTZError("PTZ busy")
    try:
        if direct and not stopping:
            cancelled = replace_motion(cam["name"])
        if cancelled is None or not cancelled.is_set():
            _move(cam, pan, tilt, home, cancelled)
    finally:
        lock.release()


def _move(cam: dict, pan, tilt, home: bool, cancelled=None) -> None:
    x, y = axis(pan), axis(tilt)
    path = ptz_path(cam)
    if home:
        command = {"action": "home"}
    elif not (x or y):
        command = {"action": "move", "direction": "stop"}
    else:
        # Bound each joystick sample so a lost Stop cannot run to the travel limit.
        h, v = position(path, cam["name"])
        sign = ptz_sign(cam["name"])
        command = {
            "action": "goto",
            "horizontal": max(0, min(359, h - sign * round(15 * x))),
            "vertical": max(0, min(180, v - sign * round(15 * y))),
        }
    if cancelled is None or not cancelled.is_set():
        ptz_call(path, cam["name"], command)


def absolute_move(cam, x, y):
    sign = ptz_sign(cam["name"])
    h, v = round((1 - sign * axis(x)) * 359 / 2), round((1 - sign * axis(y)) * 90)
    name = cam["name"]
    cancelled = replace_motion(name)
    with PTZ_LOCKS.setdefault(name, threading.Lock()):
        if not cancelled.is_set():
            ptz_call(ptz_path(cam), name, {"action": "goto", "horizontal": h, "vertical": v})


def goto_preset(cam, token):
    preset = next((p for p in view_presets(cam["name"]) if p["token"] == token), None)
    if not preset:
        raise PTZError("Unknown preset")
    absolute_move(cam, preset["pan"], preset["tilt"])


def ptz_fault(reason: str) -> str:
    return (
        "<s:Fault><s:Code><s:Value>s:Receiver</s:Value></s:Code>"
        f'<s:Reason><s:Text xml:lang="en">{xml_escape(reason)}</s:Text></s:Reason></s:Fault>'
    )


def soap_wrap(body_xml: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:tds="http://www.onvif.org/ver10/device/wsdl" '
        'xmlns:trt="http://www.onvif.org/ver10/media/wsdl" '
        'xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl" '
        'xmlns:tev="http://www.onvif.org/ver10/events/wsdl" '
        'xmlns:wsnt="http://docs.oasis-open.org/wsn/b-2" '
        'xmlns:wsa="http://www.w3.org/2005/08/addressing" '
        'xmlns:tns1="http://www.onvif.org/ver10/topics" '
        'xmlns:tt="http://www.onvif.org/ver10/schema">'
        f"<s:Body>{body_xml}</s:Body></s:Envelope>"
    ).encode("utf-8")


def build_soap_response(
    cam: dict[str, Any], action: str, root: ET.Element | None = None, req_path: str = ""
) -> str:
    """Build ONVIF SOAP body XML for a given camera and action."""
    name = cam["name"]
    nickname = xml_escape(cam["nickname"])
    mac = xml_escape(cam["mac"])
    mac_fmt = xml_escape(format_mac(cam["mac"]))
    model = xml_escape(cam["model"])
    fw = xml_escape(cam.get("fw", "1.0.0"))
    port = int(cam["port"])
    w, h = camera_resolution(cam)
    ptz = bool(cam.get("ptz", False))
    host = camera_host(cam)
    if not host:
        return ptz_fault("Camera address pending")
    base_url = f"http://{host}:{port}"
    snap_url = f"{base_url}/snapshot"
    now = datetime.now(timezone.utc)

    req_profile = ""
    if root is not None:
        req_profile = (
            root.findtext(".//{http://www.onvif.org/ver10/media/wsdl}ProfileToken")
            or root.findtext(".//ProfileToken")
            or ""
        )
    is_sub = PROTECT_SUBSTREAM and req_profile.endswith("_sub")
    rtsp_url = get_rtsp_uri(name, sub=is_sub, host=host)

    audio_out_cfg = (
        f'<tt:AudioOutputConfiguration token="AOC_{name}">'
        "<tt:Name>AudioOutputConfig</tt:Name><tt:UseCount>1</tt:UseCount>"
        f"<tt:OutputToken>AO_{name}</tt:OutputToken>"
        "<tt:SendPrimacy>www.onvif.org/ver20/HalfDuplex/Auto</tt:SendPrimacy>"
        "<tt:OutputLevel>80</tt:OutputLevel>"
        "</tt:AudioOutputConfiguration>"
        f'<tt:AudioDecoderConfiguration token="ADC_{name}">'
        "<tt:Name>AudioDecoderConfig</tt:Name><tt:UseCount>1</tt:UseCount>"
        "</tt:AudioDecoderConfiguration>"
        if PROTECT_TWO_WAY_AUDIO
        else ""
    )
    audio_cfg = (
        (
            f'<tt:AudioSourceConfiguration token="ASC_{name}">'
            "<tt:Name>AudioSourceConfig</tt:Name><tt:UseCount>1</tt:UseCount>"
            f"<tt:SourceToken>AS_{name}</tt:SourceToken>"
            "</tt:AudioSourceConfiguration>"
            f'<tt:AudioEncoderConfiguration token="AEC_{name}">'
            "<tt:Name>AAC</tt:Name><tt:UseCount>1</tt:UseCount><tt:Encoding>AAC</tt:Encoding>"
            "<tt:Bitrate>16</tt:Bitrate><tt:SampleRate>8</tt:SampleRate>"
            "<tt:Multicast><tt:Address><tt:Type>IPv4</tt:Type><tt:IPv4Address>0.0.0.0</tt:IPv4Address></tt:Address><tt:Port>0</tt:Port><tt:TTL>1</tt:TTL><tt:AutoStart>false</tt:AutoStart></tt:Multicast>"
            "<tt:SessionTimeout>PT60S</tt:SessionTimeout>"
            "</tt:AudioEncoderConfiguration>"
            if PROTECT_AUDIO_AAC
            else ""
        )
        + audio_out_cfg
    )

    ptz_cap = (
        f"<tt:PTZ><tt:XAddr>{base_url}/onvif/ptz_service</tt:XAddr></tt:PTZ>"
        if ptz
        else ""
    )
    ptz_svc = (
        f"<tds:Service><tds:Namespace>http://www.onvif.org/ver20/ptz/wsdl</tds:Namespace>"
        f"<tds:XAddr>{base_url}/onvif/ptz_service</tds:XAddr>"
        f"<tds:Version><tt:Major>2</tt:Major><tt:Minor>4</tt:Minor></tds:Version></tds:Service>"
        if ptz
        else ""
    )
    ptz_cfg = (
        f'<tt:PTZConfiguration token="PTZConfig_{name}">'
        f"<tt:Name>PTZConfig</tt:Name><tt:UseCount>1</tt:UseCount>"
        f"<tt:NodeToken>PTZNode_{name}</tt:NodeToken>"
        "<tt:DefaultContinuousPanTiltVelocitySpace>http://www.onvif.org/ver10/tptz/PanTiltSpaces/VelocityGenericSpace</tt:DefaultContinuousPanTiltVelocitySpace>"
        '<tt:DefaultPTZSpeed><tt:PanTilt x="0.5" y="0.5" space="http://www.onvif.org/ver10/tptz/PanTiltSpaces/GenericSpeedSpace"/></tt:DefaultPTZSpeed>'
        "<tt:DefaultPTZTimeout>PT5S</tt:DefaultPTZTimeout>"
        "</tt:PTZConfiguration>"
        if ptz
        else ""
    )
    profile_xml = (
        f"<tt:Name>{nickname}</tt:Name>"
        f'<tt:VideoSourceConfiguration token="VSC_{name}">'
        f"<tt:Name>VideoSourceConfig</tt:Name><tt:UseCount>1</tt:UseCount>"
        f"<tt:SourceToken>VS_{name}</tt:SourceToken>"
        f'<tt:Bounds x="0" y="0" width="{w}" height="{h}"/>'
        "</tt:VideoSourceConfiguration>"
        f'<tt:VideoEncoderConfiguration token="VEC_{name}">'
        "<tt:Name>H264</tt:Name><tt:UseCount>1</tt:UseCount><tt:Encoding>H264</tt:Encoding>"
        f"<tt:Resolution><tt:Width>{w}</tt:Width><tt:Height>{h}</tt:Height></tt:Resolution>"
        "<tt:Quality>5</tt:Quality>"
        "<tt:RateControl><tt:FrameRateLimit>20</tt:FrameRateLimit><tt:EncodingInterval>1</tt:EncodingInterval><tt:BitrateLimit>2048</tt:BitrateLimit></tt:RateControl>"
        "<tt:H264><tt:GovLength>30</tt:GovLength><tt:H264Profile>Main</tt:H264Profile></tt:H264>"
        "<tt:Multicast><tt:Address><tt:Type>IPv4</tt:Type><tt:IPv4Address>0.0.0.0</tt:IPv4Address></tt:Address><tt:Port>0</tt:Port><tt:TTL>1</tt:TTL><tt:AutoStart>false</tt:AutoStart></tt:Multicast>"
        "<tt:SessionTimeout>PT60S</tt:SessionTimeout>"
        "</tt:VideoEncoderConfiguration>"
        f"{audio_cfg}"
        f"{ptz_cfg}"
    )
    sub_profile_xml = (
        f"<tt:Name>{nickname} (Sub)</tt:Name>"
        f'<tt:VideoSourceConfiguration token="VSC_{name}">'
        f"<tt:Name>VideoSourceConfig</tt:Name><tt:UseCount>1</tt:UseCount>"
        f"<tt:SourceToken>VS_{name}</tt:SourceToken>"
        f'<tt:Bounds x="0" y="0" width="{w}" height="{h}"/>'
        "</tt:VideoSourceConfiguration>"
        f'<tt:VideoEncoderConfiguration token="VEC_{name}_sub">'
        "<tt:Name>H264_Sub</tt:Name><tt:UseCount>1</tt:UseCount><tt:Encoding>H264</tt:Encoding>"
        "<tt:Resolution><tt:Width>640</tt:Width><tt:Height>360</tt:Height></tt:Resolution>"
        "<tt:Quality>3</tt:Quality>"
        "<tt:RateControl><tt:FrameRateLimit>15</tt:FrameRateLimit><tt:EncodingInterval>1</tt:EncodingInterval><tt:BitrateLimit>512</tt:BitrateLimit></tt:RateControl>"
        "<tt:H264><tt:GovLength>30</tt:GovLength><tt:H264Profile>Baseline</tt:H264Profile></tt:H264>"
        "<tt:Multicast><tt:Address><tt:Type>IPv4</tt:Type><tt:IPv4Address>0.0.0.0</tt:IPv4Address></tt:Address><tt:Port>0</tt:Port><tt:TTL>1</tt:TTL><tt:AutoStart>false</tt:AutoStart></tt:Multicast>"
        "<tt:SessionTimeout>PT60S</tt:SessionTimeout>"
        "</tt:VideoEncoderConfiguration>"
        f"{audio_cfg}"
        f"{ptz_cfg}"
    )

    if action == "GetSystemDateAndTime":
        return (
            "<tds:GetSystemDateAndTimeResponse><tds:SystemDateAndTime>"
            "<tt:DateTimeType>NTP</tt:DateTimeType><tt:DaylightSavings>false</tt:DaylightSavings>"
            "<tt:TimeZone><tt:TZ>UTC0</tt:TZ></tt:TimeZone>"
            f"<tt:UTCDateTime><tt:Time><tt:Hour>{now.hour}</tt:Hour><tt:Minute>{now.minute}</tt:Minute><tt:Second>{now.second}</tt:Second></tt:Time>"
            f"<tt:Date><tt:Year>{now.year}</tt:Year><tt:Month>{now.month}</tt:Month><tt:Day>{now.day}</tt:Day></tt:Date></tt:UTCDateTime>"
            "</tds:SystemDateAndTime></tds:GetSystemDateAndTimeResponse>"
        )
    if action == "GetDeviceInformation":
        return (
            "<tds:GetDeviceInformationResponse>"
            "<tds:Manufacturer>Wyze</tds:Manufacturer>"
            f"<tds:Model>{model} ({nickname})</tds:Model>"
            f"<tds:FirmwareVersion>{fw}</tds:FirmwareVersion>"
            f"<tds:SerialNumber>{mac}</tds:SerialNumber>"
            f"<tds:HardwareId>{mac}</tds:HardwareId>"
            "</tds:GetDeviceInformationResponse>"
        )
    if action == "GetCapabilities":
        return (
            "<tds:GetCapabilitiesResponse><tds:Capabilities>"
            f"<tt:Device><tt:XAddr>{base_url}/onvif/device_service</tt:XAddr>"
            "<tt:System><tt:DiscoveryResolve>false</tt:DiscoveryResolve><tt:DiscoveryBye>false</tt:DiscoveryBye>"
            "<tt:RemoteDiscovery>false</tt:RemoteDiscovery><tt:SystemBackup>false</tt:SystemBackup>"
            "<tt:SystemLogging>false</tt:SystemLogging><tt:FirmwareUpgrade>false</tt:FirmwareUpgrade>"
            "<tt:SupportedVersions><tt:Major>2</tt:Major><tt:Minor>4</tt:Minor></tt:SupportedVersions></tt:System></tt:Device>"
            f"<tt:Media><tt:XAddr>{base_url}/onvif/media_service</tt:XAddr>"
            "<tt:StreamingCapabilities><tt:RTPMulticast>false</tt:RTPMulticast><tt:RTP_TCP>true</tt:RTP_TCP>"
            "<tt:RTP_RTSP_TCP>true</tt:RTP_RTSP_TCP></tt:StreamingCapabilities></tt:Media>"
            + (
                f"<tt:Events><tt:XAddr>{base_url}/onvif/event_service</tt:XAddr>"
                "<tt:WSSubscriptionPolicySupport>false</tt:WSSubscriptionPolicySupport>"
                "<tt:WSPullPointSupport>true</tt:WSPullPointSupport>"
                "<tt:WSPausableSubscriptionManagerInterfaceSupport>false</tt:WSPausableSubscriptionManagerInterfaceSupport>"
                "</tt:Events>"
                if ONVIF_EVENTS_ENABLED
                else ""
            )
            + f"{ptz_cap}</tds:Capabilities></tds:GetCapabilitiesResponse>"
        )
    if action == "GetServices":
        events_svc = (
            f"<tds:Service><tds:Namespace>http://www.onvif.org/ver10/events/wsdl</tds:Namespace>"
            f"<tds:XAddr>{base_url}/onvif/event_service</tds:XAddr>"
            f"<tds:Version><tt:Major>2</tt:Major><tt:Minor>4</tt:Minor></tds:Version></tds:Service>"
            if ONVIF_EVENTS_ENABLED
            else ""
        )
        return (
            "<tds:GetServicesResponse>"
            f"<tds:Service><tds:Namespace>http://www.onvif.org/ver10/device/wsdl</tds:Namespace><tds:XAddr>{base_url}/onvif/device_service</tds:XAddr><tds:Version><tt:Major>2</tt:Major><tt:Minor>4</tt:Minor></tds:Version></tds:Service>"
            f"<tds:Service><tds:Namespace>http://www.onvif.org/ver10/media/wsdl</tds:Namespace><tds:XAddr>{base_url}/onvif/media_service</tds:XAddr><tds:Version><tt:Major>2</tt:Major><tt:Minor>4</tt:Minor></tds:Version></tds:Service>"
            f"{events_svc}{ptz_svc}</tds:GetServicesResponse>"
        )
    if action == "GetNetworkInterfaces":
        return (
            '<tds:GetNetworkInterfacesResponse><tds:NetworkInterfaces token="eth0">'
            f"<tt:Enabled>true</tt:Enabled><tt:Info><tt:Name>eth0</tt:Name><tt:HwAddress>{mac_fmt}</tt:HwAddress><tt:MTU>1500</tt:MTU></tt:Info>"
            f"<tt:IPv4><tt:Enabled>true</tt:Enabled><tt:Config><tt:Manual><tt:Address>{host}</tt:Address><tt:PrefixLength>24</tt:PrefixLength></tt:Manual><tt:DHCP>false</tt:DHCP></tt:Config></tt:IPv4>"
            "</tds:NetworkInterfaces></tds:GetNetworkInterfacesResponse>"
        )
    if action == "GetScopes":
        safe_nick = nickname.replace(" ", "%20")
        return (
            "<tds:GetScopesResponse>"
            f"<tds:Scopes><tt:ScopeDef>Fixed</tt:ScopeDef><tt:ScopeItem>onvif://www.onvif.org/name/{safe_nick}</tt:ScopeItem></tds:Scopes>"
            f"<tds:Scopes><tt:ScopeDef>Fixed</tt:ScopeDef><tt:ScopeItem>onvif://www.onvif.org/hardware/{model}</tt:ScopeItem></tds:Scopes>"
            "<tds:Scopes><tt:ScopeDef>Fixed</tt:ScopeDef><tt:ScopeItem>onvif://www.onvif.org/Profile/Streaming</tt:ScopeItem></tds:Scopes>"
            "</tds:GetScopesResponse>"
        )
    if action == "GetProfiles":
        sub_el = (
            f'<trt:Profiles token="Profile_{name}_sub" fixed="true">{sub_profile_xml}</trt:Profiles>'
            if PROTECT_SUBSTREAM
            else ""
        )
        return (
            f'<trt:GetProfilesResponse>'
            f'<trt:Profiles token="Profile_{name}" fixed="true">{profile_xml}</trt:Profiles>'
            f"{sub_el}</trt:GetProfilesResponse>"
        )
    if action == "GetProfile":
        if is_sub:
            return f'<trt:GetProfileResponse><trt:Profile token="Profile_{name}_sub" fixed="true">{sub_profile_xml}</trt:Profile></trt:GetProfileResponse>'
        return f'<trt:GetProfileResponse><trt:Profile token="Profile_{name}" fixed="true">{profile_xml}</trt:Profile></trt:GetProfileResponse>'
    if action == "GetStreamUri":
        return (
            "<trt:GetStreamUriResponse><trt:MediaUri>"
            f"<tt:Uri>{rtsp_url}</tt:Uri><tt:InvalidAfterConnect>false</tt:InvalidAfterConnect>"
            "<tt:InvalidAfterReboot>false</tt:InvalidAfterReboot><tt:Timeout>PT60S</tt:Timeout>"
            "</trt:MediaUri></trt:GetStreamUriResponse>"
        )
    if action == "GetSnapshotUri":
        return (
            "<trt:GetSnapshotUriResponse><trt:MediaUri>"
            f"<tt:Uri>{snap_url}</tt:Uri><tt:InvalidAfterConnect>false</tt:InvalidAfterConnect>"
            "<tt:InvalidAfterReboot>false</tt:InvalidAfterReboot><tt:Timeout>PT60S</tt:Timeout>"
            "</trt:MediaUri></trt:GetSnapshotUriResponse>"
        )
    if action == "GetVideoSources":
        return (
            f'<trt:GetVideoSourcesResponse><trt:VideoSources token="VS_{name}">'
            f"<tt:Framerate>20</tt:Framerate><tt:Resolution><tt:Width>{w}</tt:Width><tt:Height>{h}</tt:Height></tt:Resolution>"
            "</trt:VideoSources></trt:GetVideoSourcesResponse>"
        )
    if action == "GetAudioOutputs" and PROTECT_TWO_WAY_AUDIO:
        return f'<trt:GetAudioOutputsResponse><trt:AudioOutputs token="AO_{name}"/></trt:GetAudioOutputsResponse>'
    if action in ("GetAudioOutputConfigurations", "GetAudioOutputConfiguration") and PROTECT_TWO_WAY_AUDIO:
        tag = "Configuration" if action.endswith("Configuration") else "Configurations"
        return (
            f'<trt:{action}Response><trt:{tag} token="AOC_{name}">'
            "<tt:Name>AudioOutputConfig</tt:Name><tt:UseCount>1</tt:UseCount>"
            f"<tt:OutputToken>AO_{name}</tt:OutputToken>"
            "<tt:SendPrimacy>www.onvif.org/ver20/HalfDuplex/Auto</tt:SendPrimacy>"
            "<tt:OutputLevel>80</tt:OutputLevel>"
            f"</trt:{tag}></trt:{action}Response>"
        )
    if action in ("GetAudioDecoderConfigurations", "GetAudioDecoderConfiguration") and PROTECT_TWO_WAY_AUDIO:
        tag = "Configuration" if action.endswith("Configuration") else "Configurations"
        return (
            f'<trt:{action}Response><trt:{tag} token="ADC_{name}">'
            "<tt:Name>AudioDecoderConfig</tt:Name><tt:UseCount>1</tt:UseCount>"
            f"</trt:{tag}></trt:{action}Response>"
        )
    if action in ("GetVideoEncoderConfiguration", "GetVideoEncoderConfigurations"):
        tag = "VideoEncoderConfiguration" if action.endswith("Configuration") else "Configurations"
        return (
            f'<trt:{action}Response><trt:{tag} token="VEC_{name}">'
            "<tt:Name>H264</tt:Name><tt:UseCount>1</tt:UseCount><tt:Encoding>H264</tt:Encoding>"
            f"<tt:Resolution><tt:Width>{w}</tt:Width><tt:Height>{h}</tt:Height></tt:Resolution>"
            "<tt:Quality>5</tt:Quality><tt:RateControl><tt:FrameRateLimit>20</tt:FrameRateLimit><tt:EncodingInterval>1</tt:EncodingInterval><tt:BitrateLimit>2048</tt:BitrateLimit></tt:RateControl>"
            "<tt:H264><tt:GovLength>30</tt:GovLength><tt:H264Profile>Main</tt:H264Profile></tt:H264>"
            "<tt:SessionTimeout>PT60S</tt:SessionTimeout>"
            f"</trt:{tag}></trt:{action}Response>"
        )
    if action == "GetVideoEncoderConfigurationOptions":
        return (
            "<trt:GetVideoEncoderConfigurationOptionsResponse><trt:Options>"
            "<tt:QualityRange><tt:Min>1</tt:Min><tt:Max>10</tt:Max></tt:QualityRange>"
            f"<tt:H264><tt:ResolutionsAvailable><tt:Width>{w}</tt:Width><tt:Height>{h}</tt:Height></tt:ResolutionsAvailable>"
            "<tt:GovLengthRange><tt:Min>1</tt:Min><tt:Max>60</tt:Max></tt:GovLengthRange>"
            "<tt:FrameRateRange><tt:Min>1</tt:Min><tt:Max>30</tt:Max></tt:FrameRateRange>"
            "<tt:EncodingIntervalRange><tt:Min>1</tt:Min><tt:Max>1</tt:Max></tt:EncodingIntervalRange>"
            "<tt:H264ProfilesSupported>Main</tt:H264ProfilesSupported></tt:H264>"
            "</trt:Options></trt:GetVideoEncoderConfigurationOptionsResponse>"
        )
    if action in ("GetNodes", "GetNode") and ptz:
        return (
            f'<tptz:{action}Response><tptz:PTZNode token="PTZNode_{name}">'
            "<tt:Name>PTZNode</tt:Name><tt:SupportedPTZSpaces>"
            "<tt:ContinuousPanTiltVelocitySpace><tt:URI>http://www.onvif.org/ver10/tptz/PanTiltSpaces/VelocityGenericSpace</tt:URI>"
            "<tt:XRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
            "<tt:YRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:YRange></tt:ContinuousPanTiltVelocitySpace>"
            "</tt:SupportedPTZSpaces><tt:MaximumNumberOfPresets>4</tt:MaximumNumberOfPresets>"
            f"<tt:HomeSupported>true</tt:HomeSupported></tptz:PTZNode></tptz:{action}Response>"
        )
    if action in ("GetConfigurations", "GetConfiguration") and ptz:
        return f"<tptz:{action}Response>{ptz_cfg}</tptz:{action}Response>"
    if action == "GetConfigurationOptions" and ptz:
        return (
            "<tptz:GetConfigurationOptionsResponse><tptz:PTZConfigurationOptions>"
            "<tt:Spaces>"
            "<tt:ContinuousPanTiltVelocitySpace><tt:URI>http://www.onvif.org/ver10/tptz/PanTiltSpaces/VelocityGenericSpace</tt:URI>"
            "<tt:XRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
            "<tt:YRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:YRange></tt:ContinuousPanTiltVelocitySpace>"
            "<tt:RelativePanTiltTranslationSpace><tt:URI>http://www.onvif.org/ver10/tptz/PanTiltSpaces/TranslationGenericSpace</tt:URI>"
            "<tt:XRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
            "<tt:YRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:YRange></tt:RelativePanTiltTranslationSpace>"
            "<tt:AbsolutePanTiltPositionSpace><tt:URI>http://www.onvif.org/ver10/tptz/PanTiltSpaces/PositionGenericSpace</tt:URI>"
            "<tt:XRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:XRange>"
            "<tt:YRange><tt:Min>-1.0</tt:Min><tt:Max>1.0</tt:Max></tt:YRange></tt:AbsolutePanTiltPositionSpace>"
            "</tt:Spaces>"
            "<tt:PTZTimeout><tt:Min>PT1S</tt:Min><tt:Max>PT10S</tt:Max></tt:PTZTimeout>"
            "</tptz:PTZConfigurationOptions></tptz:GetConfigurationOptionsResponse>"
        )
    if action in ("GetStatus", "ContinuousMove", "RelativeMove", "Stop", "GotoHomePosition"):
        if not ptz:
            return ptz_fault("PTZ unavailable")
        try:
            if action == "GetStatus":
                h, v = position(ptz_path(cam), name)
                sign = ptz_sign(name)
                return (
                    "<tptz:GetStatusResponse><tptz:PTZStatus>"
                    f'<tt:Position><tt:PanTilt x="{sign * (1 - 2*h/359):.5f}" y="{sign * (1 - v/90):.5f}"/></tt:Position>'
                    "<tt:MoveStatus><tt:PanTilt>UNKNOWN</tt:PanTilt></tt:MoveStatus>"
                    f"<tt:UtcTime>{now.strftime('%Y-%m-%dT%H:%M:%SZ')}</tt:UtcTime>"
                    "</tptz:PTZStatus></tptz:GetStatusResponse>"
                )
            if action in ("ContinuousMove", "RelativeMove"):
                field = "Velocity" if action == "ContinuousMove" else "Translation"
                pt = root.find(f".//{{*}}{field}/{{{TT_NS}}}PanTilt") if root is not None else None
                zoom = root.find(f".//{{*}}{field}/{{{TT_NS}}}Zoom") if root is not None else None
                if zoom is not None and axis(zoom.get("x", "0")) and (
                    pt is None or not (axis(pt.get("x", "0")) or axis(pt.get("y", "0")))
                ):
                    return ptz_fault("Optical zoom unavailable on this camera")
                if pt is None:
                    return ptz_fault("Missing pan/tilt vector")
                if action == "ContinuousMove":
                    continuous_move(cam, pt.get("x", "0"), pt.get("y", "0"),
                                    root.findtext(".//{*}Timeout"))
                else:
                    send_wyze_ptz(cam, pt.get("x", "0"), pt.get("y", "0"))
            else:
                send_wyze_ptz(cam, 0, 0, action == "GotoHomePosition")
            return f"<tptz:{action}Response/>"
        except PTZError as exc:
            return ptz_fault(str(exc))
    if action == "AbsoluteMove":
        pt = root.find(f".//{{*}}Position/{{{TT_NS}}}PanTilt") if root is not None else None
        if pt is None or not ptz:
            return ptz_fault("Missing position or PTZ unavailable")
        try:
            absolute_move(cam, pt.get("x"), pt.get("y"))
        except PTZError as exc:
            return ptz_fault(str(exc))
        return "<tptz:AbsoluteMoveResponse/>"
    if action in ("GotoPreset", "SetPreset", "RemovePreset") and not ptz:
        return ptz_fault("PTZ unavailable")
    if action == "GetPresets" and ptz:
        items = "".join(
            f'<tptz:Preset token="{xml_escape(p["token"])}"><tt:Name>{xml_escape(p["name"])}</tt:Name>'
            f'<tt:PTZPosition><tt:PanTilt x="{p["pan"]:.2f}" y="{p["tilt"]:.2f}"/></tt:PTZPosition></tptz:Preset>'
            for p in view_presets(name)
        )
        return f"<tptz:GetPresetsResponse>{items}</tptz:GetPresetsResponse>"
    if action == "SetPreset" and ptz:
        preset_name = ""
        preset_tok = ""
        if root is not None:
            preset_name = root.findtext(".//{http://www.onvif.org/ver20/ptz/wsdl}PresetName") or ""
            preset_tok = root.findtext(".//{http://www.onvif.org/ver20/ptz/wsdl}PresetToken") or ""
        try:
            h, v = position(ptz_path(cam), name)
        except PTZError as exc:
            return ptz_fault(str(exc))
        tok = PTZ_CTRL.set_preset(name, name=preset_name, token=preset_tok,
                                  position=(1 - 2*h/359, 1 - v/90))
        return f"<tptz:SetPresetResponse><tptz:PresetToken>{xml_escape(tok)}</tptz:PresetToken></tptz:SetPresetResponse>"
    if action == "GotoPreset" and ptz:
        preset_tok = ""
        if root is not None:
            preset_tok = root.findtext(".//{http://www.onvif.org/ver20/ptz/wsdl}PresetToken") or ""
        try:
            goto_preset(cam, preset_tok)
        except PTZError as exc:
            return ptz_fault(str(exc))
        return "<tptz:GotoPresetResponse/>"
    if action == "RemovePreset" and ptz:
        preset_tok = ""
        if root is not None:
            preset_tok = root.findtext(".//{http://www.onvif.org/ver20/ptz/wsdl}PresetToken") or ""
        if preset_tok:
            PTZ_CTRL.remove_preset(name, preset_tok)
        return "<tptz:RemovePresetResponse/>"

    # ONVIF EventService (PullPoint motion & doorbell triggers)
    if action == "GetEventProperties" and ONVIF_EVENTS_ENABLED:
        return (
            "<tev:GetEventPropertiesResponse>"
            "<tev:TopicNamespaceLocation>http://www.onvif.org/onvif/ver10/topics/topicns.xml</tev:TopicNamespaceLocation>"
            "<wsnt:FixedTopicSet>true</wsnt:FixedTopicSet>"
            "<wstop:TopicSet xmlns:wstop=\"http://docs.oasis-open.org/wsn/t-1\">"
            "<tns1:RuleEngine><CellMotionDetector><Motion wstop:topic=\"true\">"
            "<tt:MessageDescription IsProperty=\"true\">"
            "<tt:Source><tt:SimpleItemDescription Name=\"VideoSourceConfigurationToken\" Type=\"tt:ReferenceToken\"/></tt:Source>"
            "<tt:Data><tt:SimpleItemDescription Name=\"IsMotion\" Type=\"xs:boolean\"/></tt:Data>"
            "</tt:MessageDescription></Motion></CellMotionDetector></tns1:RuleEngine>"
            "<tns1:Device><Trigger><DigitalInput wstop:topic=\"true\">"
            "<tt:MessageDescription IsProperty=\"true\">"
            "<tt:Source><tt:SimpleItemDescription Name=\"InputToken\" Type=\"tt:ReferenceToken\"/></tt:Source>"
            "<tt:Data><tt:SimpleItemDescription Name=\"LogicalState\" Type=\"xs:boolean\"/></tt:Data>"
            "</tt:MessageDescription></DigitalInput></Trigger></tns1:Device>"
            "</wstop:TopicSet>"
            "<wsnt:TopicExpressionDialect>http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet</wsnt:TopicExpressionDialect>"
            "</tev:GetEventPropertiesResponse>"
        )
    if action == "CreatePullPointSubscription" and ONVIF_EVENTS_ENABLED:
        sub = EVENTS.create_subscription(name)
        sub_addr = f"{base_url}/onvif/pullpoint/{sub.sub_id}"
        return (
            "<tev:CreatePullPointSubscriptionResponse>"
            f"<tev:SubscriptionReference><wsa:Address>{sub_addr}</wsa:Address></tev:SubscriptionReference>"
            f"<wsnt:CurrentTime>{EVENTS.iso_utc(0)}</wsnt:CurrentTime>"
            f"<wsnt:TerminationTime>{EVENTS.iso_utc(EVENTS.sub_ttl)}</wsnt:TerminationTime>"
            "</tev:CreatePullPointSubscriptionResponse>"
        )
    if action in ("PullMessages", "Renew", "Unsubscribe", "SetSynchronizationPoint") and ONVIF_EVENTS_ENABLED:
        sub_id = req_path.rsplit("/", 1)[-1] if "/pullpoint/" in req_path else ""
        if action == "PullMessages":
            timeout_s = 2.0
            msg_limit = 10
            if root is not None:
                raw_to = root.findtext(".//{http://www.onvif.org/ver10/events/wsdl}Timeout") or ""
                if raw_to.startswith("PT") and raw_to.endswith("S"):
                    try:
                        timeout_s = float(raw_to[2:-1])
                    except ValueError:
                        pass
                raw_lim = root.findtext(".//{http://www.onvif.org/ver10/events/wsdl}MessageLimit") or ""
                if raw_lim.isdigit():
                    msg_limit = int(raw_lim)
            evts = EVENTS.pull_messages(sub_id, timeout=timeout_s, message_limit=msg_limit)
            notif_xml = "".join(EVENTS.format_notification_xml(e) for e in evts)
            return (
                "<tev:PullMessagesResponse>"
                f"<tev:CurrentTime>{EVENTS.iso_utc(0)}</tev:CurrentTime>"
                f"<tev:TerminationTime>{EVENTS.iso_utc(EVENTS.sub_ttl)}</tev:TerminationTime>"
                f"{notif_xml}</tev:PullMessagesResponse>"
            )
        if action == "Renew":
            EVENTS.renew_subscription(sub_id)
            return (
                "<wsnt:RenewResponse>"
                f"<wsnt:TerminationTime>{EVENTS.iso_utc(EVENTS.sub_ttl)}</wsnt:TerminationTime>"
                f"<wsnt:CurrentTime>{EVENTS.iso_utc(0)}</wsnt:CurrentTime>"
                "</wsnt:RenewResponse>"
            )
        if action == "Unsubscribe":
            EVENTS.unsubscribe(sub_id)
            return "<wsnt:UnsubscribeResponse/>"
        if action == "SetSynchronizationPoint":
            EVENTS.set_sync_point(sub_id)
            return "<tev:SetSynchronizationPointResponse/>"

    return f"<tds:{action or 'Unknown'}Response/>"


def make_handler(cam: dict[str, Any]):
    name = cam["name"]
    nickname = cam["nickname"]
    mac_fmt = format_mac(cam["mac"])
    port = int(cam["port"])

    class OnvifHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            print(f"[{name}:{port}] {self.address_string()} {fmt % args}", flush=True)

        def do_GET(self) -> None:
            if not camera_enabled(REGISTRY.get(name)):
                self.send_error(404, "Camera disabled")
                return
            if not camera_host(cam):
                self.send_error(503, "Camera address pending")
                return
            if self.path.startswith("/snapshot"):
                try:
                    with urllib.request.urlopen(
                        f"{GO2RTC_URL}/api/frame.jpeg?src={name}", timeout=15
                    ) as r:
                        data = r.read()
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except Exception as ex:
                    self.send_error(503, str(ex))
                return

            payload = json.dumps(
                {
                    "status": "ok",
                    "camera": name,
                    "nickname": nickname,
                    "mac": mac_fmt,
                    "rtsp": get_rtsp_uri(name, host=camera_host(cam)),
                    "ptz": bool(cam.get("ptz")),
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            if length > MAX_BODY_BYTES:
                self.send_error(413, "Payload Too Large")
                return
            if not camera_enabled(REGISTRY.get(name)):
                self.send_error(404, "Camera disabled")
                return
            raw = self.rfile.read(length) if length else b""
            action = ""
            root = None
            try:
                root = ET.fromstring(raw)
                body = root.find(f".//{{{SOAP_NS}}}Body")
                if body is not None and len(body) > 0:
                    action = body[0].tag.rsplit("}", 1)[-1]
            except ET.ParseError:
                pass

            if action != "GetSystemDateAndTime" and not verify_wsse_or_basic(
                self.headers, root, ONVIF_USER, ONVIF_PASS
            ):
                self.send_error(401, "Unauthorized")
                return

            if action in ("ContinuousMove", "RelativeMove", "AbsoluteMove", "GotoPreset", "SetPreset", "RemovePreset", "Stop", "GotoHomePosition", "GetStatus") and not motor_access(cam, self.client_address[0]):
                self.send_error(403, "PTZ access denied")
                return
            response = build_soap_response(cam, action, root, req_path=self.path)
            if response.startswith("<s:Fault>") and action in (
                "ContinuousMove", "RelativeMove", "AbsoluteMove", "Stop", "GetStatus", "GotoPreset"
            ):
                # Log only fixed action and reason categories, never SOAP data or credentials.
                reason = next((label for label in ("PTZ busy", "Optical zoom unavailable",
                               "Unknown preset", "Invalid PTZ vector", "Pan V3 control unavailable")
                               if label in response), "other")
                print(f"[ptz] port {port} {action} fault: {reason}", flush=True)
            out = soap_wrap(response)
            self.send_response(500 if response.startswith("<s:Fault>") else 200)
            self.send_header("Content-Type", "application/soap+xml; charset=utf-8")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    return OnvifHandler


def build_probe_match(cam: dict[str, Any], msg_id: str) -> bytes:
    port = int(cam["port"])
    mac = xml_escape(cam["mac"])
    model = xml_escape(cam["model"])
    nick = xml_escape(cam["nickname"].replace(" ", "%20"))
    safe_msg_id = xml_escape(msg_id)
    host = camera_host(cam)
    if not host:
        raise ValueError("Camera address pending")
    xaddr = f"http://{host}:{port}/onvif/device_service"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
        'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
        'xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
        f"<s:Header><a:MessageID>urn:uuid:{uuid.uuid4()}</a:MessageID>"
        f"<a:RelatesTo>{safe_msg_id}</a:RelatesTo>"
        "<a:To>http://schemas.xmlsoap.org/ws/2004/08/addressing/role/anonymous</a:To>"
        "<a:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/ProbeMatches</a:Action></s:Header>"
        "<s:Body><d:ProbeMatches><d:ProbeMatch>"
        f"<a:EndpointReference><a:Address>urn:uuid:wyze-onvif-{mac.lower()}</a:Address></a:EndpointReference>"
        "<d:Types>dn:NetworkVideoTransmitter</d:Types>"
        f"<d:Scopes>onvif://www.onvif.org/type/video_encoder onvif://www.onvif.org/hardware/{model} "
        f"onvif://www.onvif.org/name/{nick} onvif://www.onvif.org/Profile/Streaming</d:Scopes>"
        f"<d:XAddrs>{xaddr}</d:XAddrs><d:MetadataVersion>1</d:MetadataVersion>"
        "</d:ProbeMatch></d:ProbeMatches></s:Body></s:Envelope>"
    ).encode("utf-8")


def discovery_targets(cameras, source):
    """A Protect console can combine different ONVIF ports on the same host."""
    if not PROTECT_DISCOVERY_CAMERA:
        return cameras
    if source != PTZ_CONTROLLER:
        return [cam for cam in cameras if camera_host(cam) == HOST_IP]
    matches = [cam for cam in cameras if cam["name"] == PROTECT_DISCOVERY_CAMERA]
    if len(matches) != 1:
        return []
    for cam in cameras:
        host = camera_host(cam)
        if host and host != HOST_IP and sum(camera_host(c) == host for c in cameras) == 1:
            matches.append(cam)
    return matches


def send_match(sock, cam, msg_id, addr):
    payload = build_probe_match(cam, msg_id)
    host = camera_host(cam)
    if not (CAMERA_IPS or AUTO_POLICY):
        sock.sendto(payload, addr)
    else:
        # Linux IP_PKTINFO selects the alias without changing the primary
        # socket, multicast membership, source port or routing table.
        pkt = struct.pack("=I4s4s", 0, socket.inet_aton(host), bytes(4))
        sock.sendmsg([payload], [(socket.IPPROTO_IP, getattr(socket, "IP_PKTINFO", 8), pkt)], 0, addr)


def address_available(cam):
    host = camera_host(cam)
    if not host or (requesting_lease(cam) and lease_address(cam["port"]) != host):
        return False
    if host == HOST_IP:
        return True
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind((host, 0))
        return True
    except OSError:
        return False


def discovery_states(cameras):
    with _LISTENER_LOCK:
        listening = set(_ACTIVE_LISTENERS)
    active = [c for c in cameras if c.get("enabled", True) and c["name"] in listening]
    targets = discovery_targets(active, PTZ_CONTROLLER)
    states = {}
    for cam in cameras:
        if not cam.get("enabled", True):
            state = "Disabled"
        elif not address_available(cam):
            state = "Requesting DHCP address" if requesting_lease(cam) else "Waiting for virtual IP"
        elif cam["name"] not in listening:
            state = "Listener unavailable"
        elif not WS_DISCOVERY_ENABLED or not DISCOVERY_READY.is_set():
            state = "Discovery unavailable"
        elif cam in targets:
            state = "Discoverable"
        elif camera_host(cam) == HOST_IP and cam["name"] != PROTECT_DISCOVERY_CAMERA:
            state = "Needs separate IP"
        else:
            state = "Check primary or duplicate address"
        states[cam["name"]] = state
    return states


def ws_discovery_loop(cameras: list[dict[str, Any]] | None = None) -> None:
    """Respond to ONVIF WS-Discovery probes on 239.255.255.250:3702."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", 3702))
        mreq = struct.pack("4sl", socket.inet_aton("239.255.255.250"), socket.INADDR_ANY)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        DISCOVERY_READY.set()
        print("[ws-discovery] Listening on 239.255.255.250:3702", flush=True)
    except Exception as ex:
        print(f"[ws-discovery] Failed to bind 3702: {ex}", flush=True)
        return

    while True:
        try:
            data, addr = sock.recvfrom(4096)
            text = data.decode("utf-8", errors="ignore")
            if "Probe" not in text:
                continue
            msg_id = None
            try:
                root = ET.fromstring(text)
                el = root.find(
                    ".//{http://schemas.xmlsoap.org/ws/2004/08/addressing}MessageID"
                )
                if el is not None and el.text:
                    msg_id = el.text.strip()
            except ET.ParseError:
                pass
            if not msg_id:
                continue
            active_cams = REGISTRY.enabled_cameras() if cameras is None else cameras
            with _LISTENER_LOCK:
                listening = set(_ACTIVE_LISTENERS)
            active_cams = [c for c in active_cams if c["name"] in listening and address_available(c)]
            for cam in discovery_targets(active_cams, addr[0]):
                try:
                    send_match(sock, cam, msg_id, addr)
                except OSError as ex:
                    print(f"[ws-discovery] reply failed on port {cam['port']}: {ex}", flush=True)
        except Exception as ex:
            print(f"[ws-discovery] error: {ex}", flush=True)


class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def start_onvif_listener(cam: dict[str, Any]) -> bool:
    """Start an ONVIF HTTP server for a camera if not already running."""
    name = cam["name"]
    port = int(cam["port"])
    with _LISTENER_LOCK:
        if name in _ACTIVE_LISTENERS:
            return False
        if not camera_enabled(cam) or not camera_enabled(REGISTRY.get(name)):
            return False
        try:
            if (CAMERA_IPS or AUTO_POLICY) and not (REGISTRY.get(name) or {}).get("enabled", False):
                return False
            if requesting_lease(cam):
                lease = lease_address(port)
                if not lease or lease != AUTO_ADDRESSES.get(port, lease):
                    return False
                if any(p != port and ip == lease for p, ip in AUTO_ADDRESSES.items()):
                    return False
                AUTO_ADDRESSES[port] = lease
            bind_ip = camera_host(cam) if CAMERA_IPS or AUTO_POLICY else "0.0.0.0"
            if not bind_ip:
                return False
            srv = ThreadedTCPServer((bind_ip, port), make_handler(cam))
        except OSError as ex:
            print(f"[onvif] Failed to bind {name} on :{port}: {ex}", flush=True)
            return False
        _ACTIVE_LISTENERS[name] = srv
        if cam.get("ptz"):
            # Direct Pan V3 support is a hardware capability. A transient cold
            # motor session must not cause Protect to cache a video-only profile.
            cam["ptz"] = bool(name in PAN3_CAMERAS and cam.get("model") == "HL_PAN3"
                              and cam.get("mac"))
            threading.Thread(target=probe_ptz, args=(cam, srv), daemon=True).start()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(
        f"[onvif] Serving {cam['nickname']} ({name}) on {camera_host(cam)}:{port} (PTZ={cam.get('ptz', False)}, AAC={PROTECT_AUDIO_AAC})",
        flush=True,
    )
    return True


def stop_onvif_listener(cam_name: str) -> bool:
    """Stop and unbind an active ONVIF HTTP server for a camera."""
    with _LISTENER_LOCK:
        srv = _ACTIVE_LISTENERS.pop(cam_name, None)
    if srv is None:
        return False
    try:
        srv.shutdown()
        srv.server_close()
    except Exception:
        pass
    print(f"[onvif] Stopped ONVIF listener for {cam_name}", flush=True)
    return True


def camera_sync_loop(interval: float = 60.0) -> None:
    """Periodically sync new cameras from wyze-bridge and start listeners for newly enabled ones."""
    while True:
        time.sleep(interval)
        try:
            newly_enabled = REGISTRY.sync_from_wyze_bridge(WYZE_BRIDGE_URL)
            started = []
            for cam in newly_enabled:
                if start_onvif_listener(cam):
                    started.append(cam["name"])
            if started:
                WATCHDOG.ensure_protect_streams(started)
        except Exception as ex:
            print(f"[sync] wyze-bridge sync error: {ex}", flush=True)


def make_dashboard_handler(cameras: list[dict[str, Any]] | None = None):
    def _current_cameras() -> list[dict[str, Any]]:
        reg_cams = REGISTRY.all_cameras()
        if reg_cams:
            return reg_cams
        return list(cameras or [])

    def _find_cam(cam_name: str) -> dict[str, Any] | None:
        cam = REGISTRY.get(cam_name)
        if cam:
            return cam
        for c in cameras or []:
            if c.get("name") == cam_name:
                return c
        return None

    def _build_status_dict() -> dict[str, Any]:
        go2rtc_port = int(GO2RTC_URL.rsplit(":", 1)[-1]) if ":" in GO2RTC_URL else 1984
        cur_cams = _current_cameras()
        states = discovery_states(cur_cams)
        records = adoption_records()
        return {
            "status": "ok",
            "version": APP_VERSION,
            "host_ip": HOST_IP,
            "rtsp_port": RTSP_PORT,
            "go2rtc_port": go2rtc_port,
            "ws_discovery": WS_DISCOVERY_ENABLED and DISCOVERY_READY.is_set(),
            "onvif_events": ONVIF_EVENTS_ENABLED,
            "audio_aac": PROTECT_AUDIO_AAC,
            "substream": PROTECT_SUBSTREAM,
            "two_way_audio": PROTECT_TWO_WAY_AUDIO,
            "keystone": (endpoint := check_keystone_status()),
            "onvif_user": ONVIF_USER,
            "onvif_pass_hint": "(set via ONVIF_PASS env var)",
            "cameras": [
                {
                    "name": c["name"],
                    "nickname": c["nickname"],
                    "mac": format_mac(c["mac"]),
                    "model": c["model"],
                    "fw": c.get("fw", "1.0.0"),
                    "port": int(c["port"]),
                    "host": (endpoint_ip := camera_host(c) if address_available(c) and c.get("enabled", True) else None),
                    "discovery": states[c["name"]],
                    "can_request_lease": managed(c) and not requesting_lease(c),
                    "adoption_verified": adoption_date(c, records),
                    "width": camera_resolution(c)[0],
                    "height": camera_resolution(c)[1],
                    "ptz": bool(c.get("ptz", False)),
                    "directPtz": c["name"] in PAN3_CAMERAS,
                    "wakeable": bool(c.get("wakeable") or c.get("model") in WAKE_MODELS),
                    "enabled": bool(c.get("enabled", True)),
                    "presets": view_presets(c["name"]) if c.get("ptz") else [],
                    "health": (h := get_combined_health(c["name"])),
                    "events": EVENTS.get_camera_event_status(c["name"]),
                    "keystone": compute_keystone_readiness(c, h, endpoint),
                    "rtsp": get_rtsp_uri(c["name"], host=endpoint_ip) if endpoint_ip else None,
                }
                for c in cur_cams
            ],
        }

    class DashboardHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            print(f"[ui:{DASHBOARD_PORT}] {self.address_string()} {fmt % args}", flush=True)

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                body = DASHBOARD_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/health":
                body = b'{"status":"ok"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/api/status":
                payload = json.dumps(_build_status_dict()).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return

            if path == "/api/events/stream":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                try:
                    for _ in range(120):
                        msg = f"data: {json.dumps(_build_status_dict())}\n\n".encode("utf-8")
                        self.wfile.write(msg)
                        self.wfile.flush()
                        time.sleep(5)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                return

            if path.startswith("/api/snapshot/"):
                cam_name = path.removeprefix("/api/snapshot/").strip("/")
                cam = _find_cam(cam_name)
                if not cam:
                    self.send_error(404, "Unknown camera")
                    return
                if not camera_enabled(REGISTRY.get(cam_name)):
                    self.send_error(404, "Camera disabled")
                    return
                try:
                    with urllib.request.urlopen(
                        f"{GO2RTC_URL}/api/frame.jpeg?src={cam_name}", timeout=15
                    ) as r:
                        data = r.read()
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except Exception as ex:
                    self.send_error(503, str(ex))
                return

            self.send_error(404, "Not found")

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            if path.startswith("/api/ptz/"):
                if not verify_wsse_or_basic(self.headers, None, ONVIF_USER, ONVIF_PASS):
                    self.send_error(401, "Unauthorized")
                    return
                cam_name = path.removeprefix("/api/ptz/").strip("/")
                cam = _find_cam(cam_name)
                if not cam or not cam.get("ptz"):
                    self.send_error(404, "PTZ camera not found")
                    return
                if not camera_enabled(REGISTRY.get(cam_name)):
                    self.send_error(404, "Camera disabled")
                    return
                if not dashboard_motor_access(cam, self.client_address[0], self.headers):
                    self.send_error(403, "PTZ access denied")
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self.send_error(400, "Invalid payload length")
                    return
                if length < 0 or length > MAX_BODY_BYTES:
                    self.send_error(413, "Payload Too Large")
                    return
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    req_data = json.loads(raw.decode("utf-8"))
                except ValueError:
                    self.send_error(400, "Invalid JSON")
                    return
                if not isinstance(req_data, dict) or not isinstance(req_data.get("home", False), bool):
                    self.send_error(400, "Invalid PTZ request")
                    return
                try:
                    if "prepare" in req_data:
                        if (len(req_data) != 1 or req_data["prepare"] is not True
                                or cam_name not in PAN3_CAMERAS):
                            self.send_error(400, "Invalid PTZ preparation")
                            return
                        # Performs a read only. The motor serializes concurrent requests.
                        position(ptz_path(cam), cam_name)
                    elif req_data.get("preset"):
                        goto_preset(cam, str(req_data["preset"]))
                    else:
                        send_wyze_ptz(cam, req_data.get("pan", 0), req_data.get("tilt", 0),
                                  req_data.get("home", False))
                    res = {"ok": True}
                except PTZError as exc:
                    res = {"ok": False, "error": str(exc)}
                body = json.dumps(res).encode("utf-8")
                self.send_response(200 if res.get("ok") else 502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path.startswith("/api/restart-stream/"):
                if not verify_wsse_or_basic(self.headers, None, ONVIF_USER, ONVIF_PASS):
                    self.send_error(401, "Unauthorized")
                    return
                cam_name = path.removeprefix("/api/restart-stream/").strip("/")
                cam = _find_cam(cam_name)
                if not cam:
                    self.send_error(404, "Unknown camera")
                    return
                if not camera_enabled(REGISTRY.get(cam_name)):
                    self.send_error(404, "Camera disabled")
                    return
                if not dashboard_motor_access(cam, self.client_address[0], self.headers):
                    self.send_error(403, "Stream reset denied")
                    return
                res = WATCHDOG.reset_stream(cam_name)
                body = json.dumps(res).encode("utf-8")
                self.send_response(200 if res.get("ok") else 502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path.startswith("/api/cameras/") and path.endswith("/onvif"):
                if not verify_wsse_or_basic(self.headers, None, ONVIF_USER, ONVIF_PASS):
                    self.send_error(401, "Unauthorized")
                    return
                if not toggle_allowed(self.client_address[0], self.headers):
                    self.send_error(403, "Use the authorized bridge dashboard")
                    return
                cam_name = path.removeprefix("/api/cameras/").removesuffix("/onvif").strip("/")
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length <= 0:
                        raise ValueError
                except ValueError:
                    self.send_error(400, "Invalid content length")
                    return
                if length > MAX_BODY_BYTES:
                    self.send_error(413, "Payload Too Large")
                    return
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    req_data = json.loads(raw.decode("utf-8"))
                except ValueError:
                    self.send_error(400, "Invalid JSON")
                    return
                if not isinstance(req_data, dict) or type(req_data.get("enabled")) is not bool:
                    self.send_error(400, "Expected boolean enabled")
                    return
                enabled = req_data["enabled"]
                with TOGGLE_LOCK:
                    cam = REGISTRY.get(cam_name)
                    if not cam:
                        self.send_error(404, "Unknown camera")
                        return
                    try:
                        updated = REGISTRY.set_enabled(cam_name, enabled, auto_lease=managed(cam))
                    except OSError:
                        self.send_error(503, "Could not save ONVIF request")
                        return
                    stream_result = None
                    if enabled:
                        if requesting_lease(updated) and cam_name in _ACTIVE_LISTENERS and not camera_host(updated):
                            stop_onvif_listener(cam_name)
                        start_onvif_listener(updated)
                        stream_result = WATCHDOG.set_camera_stream(cam_name, "start")
                        WATCHDOG.ensure_protect_streams([cam_name])
                    else:
                        stop_onvif_listener(cam_name)
                        stream_result = WATCHDOG.set_camera_stream(cam_name, "stop")
                    # The registry write already succeeded; a failed engine
                    # stream call must not be reported as a clean disable.
                    if isinstance(stream_result, dict) and not stream_result.get("ok"):
                        # Fail loud on stop (video keeps being pulled); on a
                        # failed start the camera is ONVIF-ready anyway, so
                        # report success and let the dashboard retry.
                        if not enabled:
                            self.send_error(
                                502, "Camera saved but the engine stream stop failed"
                            )
                            return
                body = json.dumps({"ok": True, "camera": updated}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path.startswith("/api/cameras/") and path.endswith("/wake"):
                if not verify_wsse_or_basic(self.headers, None, ONVIF_USER, ONVIF_PASS):
                    self.send_error(401, "Unauthorized")
                    return
                cam_name = path.removeprefix("/api/cameras/").removesuffix("/wake").strip("/")
                cam = _find_cam(cam_name)
                if not cam:
                    self.send_error(404, "Unknown camera")
                    return
                if not camera_enabled(REGISTRY.get(cam_name)):
                    self.send_error(404, "Camera disabled")
                    return
                res = wake_wyze_camera(
                    cam_name=cam["name"],
                    mac=cam["mac"],
                    model=cam["model"],
                    state_json=STATE_JSON,
                    go2rtc_url=GO2RTC_URL,
                )
                body = json.dumps(res).encode("utf-8")
                self.send_response(200 if res.get("ok") else 502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path.startswith("/api/events/"):
                if not verify_wsse_or_basic(self.headers, None, ONVIF_USER, ONVIF_PASS):
                    self.send_error(401, "Unauthorized")
                    return
                cam_name = path.removeprefix("/api/events/").strip("/")
                if not _find_cam(cam_name):
                    self.send_error(404, "Unknown camera")
                    return
                length = int(self.headers.get("Content-Length", "0"))
                if length > MAX_BODY_BYTES:
                    self.send_error(413, "Payload Too Large")
                    return
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    req_data = json.loads(raw.decode("utf-8"))
                except ValueError:
                    self.send_error(400, "Invalid JSON")
                    return
                res = EVENTS.trigger_event(
                    cam_name=cam_name,
                    kind=str(req_data.get("kind", "motion")),
                    active=bool(req_data.get("active", True)),
                    auto_clear=bool(req_data.get("auto_clear", True)),
                )
                body = json.dumps(res).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            self.send_error(404, "Not found")

    return DashboardHandler


def get_or_create_install_id(id_file: str = TELEMETRY_ID_FILE) -> str:
    """Return a locally generated random UUIDv4 (never derived from MAC, IP, or account)."""
    try:
        if os.path.isfile(id_file):
            existing = open(id_file, "r", encoding="utf-8").read().strip()
            if existing:
                return existing
        new_id = str(uuid.uuid4())
        os.makedirs(os.path.dirname(id_file) or ".", exist_ok=True)
        with open(id_file, "w", encoding="utf-8") as f:
            f.write(new_id)
        return new_id
    except OSError:
        return str(uuid.uuid4())


def build_telemetry_payload(camera_count: int, install_id: str | None = None) -> dict[str, Any]:
    """Build strictly anonymous telemetry payload: install_id, version, and integer camera count only."""
    return {
        "install_id": install_id or get_or_create_install_id(),
        "version": APP_VERSION,
        "cameras": int(camera_count),
    }


def telemetry_loop(camera_count: int) -> None:
    """Send anonymous install + camera count heartbeat every 24h when TELEMETRY=true and TELEMETRY_URL is set."""
    if not TELEMETRY_ENABLED or not TELEMETRY_URL:
        return
    install_id = get_or_create_install_id()
    while True:
        try:
            payload = json.dumps(build_telemetry_payload(camera_count, install_id)).encode("utf-8")
            req = urllib.request.Request(
                TELEMETRY_URL,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=5).read()
        except Exception:
            pass
        time.sleep(24 * 60 * 60)


def maintain_motor(name: str, listener: ThreadedTCPServer) -> None:
    # Protect has no dashboard hover event. Refresh before the helper idles out
    # at 120s, without caching a position or issuing any movement.
    while True:
        time.sleep(45)
        with _LISTENER_LOCK:
            if _ACTIVE_LISTENERS.get(name) is not listener:
                return
        try:
            MOTORS[name].keep_warm()
        except MotorError:
            print("[ptz] Idle read failed, will reconnect on demand", flush=True)


def probe_ptz(cam: dict, listener: ThreadedTCPServer | None = None) -> None:
    """Keep video discovery available while the control bridge starts."""
    if not camera_enabled(cam) or not camera_enabled(REGISTRY.get(cam["name"])):
        return
    for attempt in range(6):
        try:
            position(ptz_path(cam), cam["name"])
        except PTZError as exc:
            if attempt == 5:
                state = "Motor unavailable" if cam.get("ptz") else "Disabled"
                print(f"[ptz] {state} on port {cam['port']}: {exc}", flush=True)
                return
            time.sleep(5)
        else:
            cam["ptz"] = True
            if listener is not None and cam["name"] in PAN3_KEEP_WARM:
                maintain_motor(cam["name"], listener)
            return


def main() -> None:
    # Seed explicit static cameras (if configured) to preserve exact port assignments,
    # then merge the full camera fleet from wyze-bridge so every camera is visible in the UI.
    raw_env = os.getenv("ONVIF_CAMERAS", "").strip()
    cfg_file = os.getenv("ONVIF_CAMERAS_FILE", "/config/cameras.json")
    static_cams: list[dict[str, Any]] = []
    if raw_env:
        static_cams = json.loads(raw_env)
    elif os.path.isfile(cfg_file):
        with open(cfg_file, "r", encoding="utf-8") as f:
            static_cams = json.load(f)

    if static_cams:
        REGISTRY.seed_static(static_cams)
        # If static cameras were provided without an explicit allowlist, keep newly discovered
        # wyze-bridge cameras OFF by default so they don't flood UniFi Protect unexpectedly.
        if not REGISTRY.allowlist:
            REGISTRY.allowlist = {c["name"].lower() for c in static_cams if c.get("name")}

    ext_env = os.getenv("EXTERNAL_CAMERAS", "").strip()
    ext_file = os.getenv("EXTERNAL_CAMERAS_FILE", "/config/external_cameras.json")
    ext_cams: list[dict[str, Any]] = []
    if ext_env:
        ext_cams = json.loads(ext_env)
    elif os.path.isfile(ext_file):
        with open(ext_file, "r", encoding="utf-8") as f:
            ext_cams = json.load(f)
    if ext_cams:
        REGISTRY.register_external(ext_cams)
        WATCHDOG.ensure_external_streams(ext_cams)

    for attempt in range(1, 31):
        try:
            REGISTRY.sync_from_wyze_bridge(WYZE_BRIDGE_URL)
            if REGISTRY.all_cameras() or static_cams:
                break
            print(
                f"[sync] Engine reachable but 0 cameras synced yet ({attempt}/30)",
                flush=True,
            )
        except Exception as ex:
            if static_cams or ext_cams:
                print(f"[sync] wyze-bridge not ready yet ({ex}); continuing with configured cameras", flush=True)
                break
            print(
                f"[discover] Waiting for wyze-bridge at {WYZE_BRIDGE_URL} ({attempt}/30): {ex}",
                flush=True,
            )
        time.sleep(3)

    all_cams = REGISTRY.all_cameras()
    if not all_cams:
        print("[onvif] No cameras configured or discovered; exiting.", flush=True)
        return

    threading.Thread(
        target=WATCHDOG.run_forever,
        args=(lambda: [c["name"] for c in REGISTRY.enabled_cameras()],),
        daemon=True,
    ).start()
    threading.Thread(target=camera_sync_loop, daemon=True).start()

    if TELEMETRY_ENABLED and TELEMETRY_URL:
        threading.Thread(target=telemetry_loop, args=(len(all_cams),), daemon=True).start()

    if DASHBOARD_PORT > 0:
        ui_srv = ThreadedTCPServer(("0.0.0.0", DASHBOARD_PORT), make_dashboard_handler())
        threading.Thread(target=ui_srv.serve_forever, daemon=True).start()
        print(f"[ui] Dashboard listening on http://{HOST_IP}:{DASHBOARD_PORT}", flush=True)

    enabled_cams = REGISTRY.enabled_cameras()
    WATCHDOG.ensure_protect_streams([c["name"] for c in enabled_cams])
    for cam in enabled_cams:
        start_onvif_listener(cam)

    if WS_DISCOVERY_ENABLED:
        threading.Thread(target=ws_discovery_loop, daemon=True).start()

    while True:
        time.sleep(3 if AUTO_POLICY else 10 if CAMERA_IPS else 60)
        # The host DHCP unit can finish later than Docker at boot.
        if CAMERA_IPS or AUTO_POLICY:
            for cam in REGISTRY.enabled_cameras():
                if requesting_lease(cam) or address_available(cam):
                    start_onvif_listener(cam)


if __name__ == "__main__":
    main()
