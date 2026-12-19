"""Pan V3 motor control over a private pipe, independent of WebRTC video."""

import http.client
import ipaddress
import json
import os
import select
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

STATE = Path(os.getenv("STATE_JSON", "/wyze-config/wyze-bridge.state.json"))
HELPER = "/app/wyze-motor"


class MotorError(Exception):
    """Sanitized transport error."""


def camera_url(mac: str) -> str:
    auth = json.loads(STATE.read_bytes())["auth"]
    payload = {
        "access_token": auth["access_token"],
        "phone_id": auth["phone_id"],
        "app_name": "com.hualai.WyzeCam",
        "app_ver": "com.hualai.WyzeCam___2.50.0",
        "app_version": "2.50.0",
        "phone_system_type": 1,
        "sc": "9f275790cab94a72bd206c8876429f3c",
        "sv": "9d74946e652647e9b6c9d59326aef104",
        "ts": int(time.time() * 1000),
    }
    req = urllib.request.Request(
        "https://api.wyzecam.com/app/v2/home_page/get_object_list",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=5) as response:
        devices = json.load(response)["data"]["device_list"]
    matches = [
        d for d in devices if d.get("mac") == mac and d.get("product_model") == "HL_PAN3"
    ]
    if len(matches) != 1:
        raise MotorError("Pan V3 identity mismatch")
    device = matches[0]
    info = device["device_params"]
    host = ipaddress.IPv4Address(info["ip"])
    if not any(host in ipaddress.ip_network(net) for net in (
        "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"
    )) or info.get("dtls") != 1 or not info.get("p2p_id") or not device.get("enr"):
        raise MotorError("Pan V3 requires a private DTLS address")
    query = urllib.parse.urlencode({
        "uid": info["p2p_id"], "enr": device["enr"], "mac": mac,
        "model": "HL_PAN3", "dtls": "true",
    })
    return f"wyze://{host}?{query}"


class Motor:
    def __init__(self, mac: str):
        self.mac = mac
        self.lock = threading.Lock()
        self.process = None
        self.url = ""
        self.expires = 0.0

    def close(self):
        p, self.process = self.process, None
        if p is not None:
            if p.poll() is None:
                p.kill()
            p.wait()
            p.stdin.close()
            p.stdout.close()

    def call(self, cmd: dict | None):
        with self.lock:
            # The camera can drop its idle DTLS session before our helper exits.
            # Reconnect once for readback only. Never replay a motor command.
            reuse = self.process is not None and self.process.poll() is None
            try:
                return self._exchange(cmd)
            except MotorError:
                if cmd is not None or not reuse:
                    raise
                return self._exchange(None)

    def keep_warm(self):
        """Refresh an existing session only. Never queue behind movement or retry."""
        if not self.lock.acquire(blocking=False):
            return
        try:
            self._exchange(None, idle=True)
        finally:
            self.lock.release()

    def _exchange(self, cmd: dict | None, *, idle: bool = False):
        try:
            if self.process is None or self.process.poll() is not None:
                if idle:
                    return None
                self.close()
                if time.monotonic() >= self.expires:
                    self.url = camera_url(self.mac)
                    self.expires = time.monotonic() + 900
                self.process = subprocess.Popen(
                    [HELPER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, env={}, bufsize=0,
                )
                self.process.stdin.write(self.url.encode() + b"\n")
            p = self.process
            request = cmd or {"action": "position"}
            if request == {"action": "move", "direction": "stop"}:
                request = {"action": "stop"}
            p.stdin.write(json.dumps(request).encode() + b"\n")
            if not select.select([p.stdout], [], [], 0.5 if idle else 8)[0]:
                raise TimeoutError
            result = json.loads(p.stdout.readline(512))
            if cmd and result is not True:
                raise ValueError
            return result
        except (KeyError, ValueError, OSError, TypeError, AttributeError,
                http.client.HTTPException) as exc:
            self.close()
            self.expires = 0
            raise MotorError("Pan V3 control unavailable") from exc
