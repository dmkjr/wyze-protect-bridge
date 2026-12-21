"""Deterministic MAC-keyed ONVIF port registry and dynamic wyze-bridge camera sync."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import urllib.request
from typing import Any

PTZ_MODELS = {"WYZECP1_JEF", "HL_PAN2", "HL_PAN3", "HL_PAN4", "HL_PANP", "ME_WCO3"}
WAKE_MODELS = {"GW_DBD", "AN_RSCW", "WVOD1", "HL_WCO2", "HL_DB2", "GW_BE1"}
MODEL_RESOLUTIONS = {
    "HL_CAM4": (2560, 1440),
    "HL_PAN3": (1920, 1440),
    "HL_CAM3P": (2560, 1440),
    "HL_DB2": (2048, 1536),
}


class CameraRegistry:
    """Maintains stable MAC -> (port, enabled) assignments and hot-syncs cameras from wyze-bridge."""

    def __init__(
        self,
        registry_file: str = "/wyze-config/onvif-registry.json",
        base_port: int = 8001,
        allowlist: set[str] | None = None,
    ) -> None:
        self.registry_file = registry_file
        self.base_port = base_port
        self.allowlist = {c.lower() for c in (allowlist or set()) if c}
        self._lock = threading.Lock()
        self._persisted: dict[str, dict[str, Any]] = self._load()
        self._cameras: dict[str, dict[str, Any]] = {}  # keyed by cam name

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            if os.path.isfile(self.registry_file):
                with open(self.registry_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
        return {}

    def _save(self) -> None:
        directory = os.path.dirname(self.registry_file) or "."
        os.makedirs(directory, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as f:
            try:
                json.dump(self._persisted, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
                os.replace(f.name, self.registry_file)
            finally:
                if os.path.exists(f.name):
                    os.unlink(f.name)

    def _save_discovered(self) -> None:
        # Inventory refresh can still serve cameras on a read-only mount.
        # Explicit dashboard changes must instead fail if not durable.
        try:
            self._save()
        except OSError as exc:
            print(f"[registry] Cannot persist discovered cameras (errno={exc.errno})", flush=True)

    def lease_requested(self, cam: dict[str, Any]) -> bool:
        with self._lock:
            rec = self._persisted.get(str(cam["mac"]).upper(), {})
            return rec.get("port") == cam["port"] and rec.get("auto_lease") is True

    def _next_free_port(self) -> int:
        used = {int(v["port"]) for v in self._persisted.values() if "port" in v}
        port = self.base_port
        while port in used:
            port += 1
        return port

    def seed_static(self, cams: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Seed registry from explicit ONVIF_CAMERAS / cameras.json entries."""
        changed = False
        with self._lock:
            for c in cams:
                mac = str(c.get("mac") or c["name"]).upper()
                port = int(c["port"])
                if mac not in self._persisted:
                    self._persisted[mac] = {"port": port, "enabled": True}
                    changed = True
                entry = dict(c)
                entry["port"] = int(self._persisted[mac]["port"])
                entry["enabled"] = bool(self._persisted[mac].get("enabled", True))
                self._cameras[entry["name"]] = entry
            if changed:
                self._save_discovered()
            return list(self._cameras.values())

    @staticmethod
    def synthetic_mac(cam_name: str) -> str:
        """Generate a deterministic locally-administered unicast MAC from cam_name."""
        digest = hashlib.sha1(f"wpb-ext:{cam_name}".encode("utf-8")).digest()
        first = (digest[0] | 0x02) & 0xFE
        return f"{first:02X}" + "".join(f"{b:02X}" for b in digest[1:6])

    def register_external(self, ext_cams: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Register arbitrary go2rtc/RTSP cameras so they appear in ONVIF & Dashboard."""
        added: list[dict[str, Any]] = []
        changed = False
        with self._lock:
            for c in ext_cams:
                name = str(c.get("name") or "").strip()
                if not name:
                    continue
                mac = str(c.get("mac") or self.synthetic_mac(name)).replace(":", "").replace("-", "").upper()
                if mac not in self._persisted:
                    port = int(c["port"]) if c.get("port") else self._next_free_port()
                    self._persisted[mac] = {"port": port, "enabled": bool(c.get("enabled", True))}
                    changed = True
                rec = self._persisted[mac]
                entry = {
                    "name": name,
                    "nickname": str(c.get("nickname") or name),
                    "mac": mac,
                    "model": str(c.get("model") or "GENERIC_RTSP"),
                    "fw": str(c.get("fw") or "1.0.0"),
                    "port": int(rec["port"]),
                    "width": int(c.get("width") or 1920),
                    "height": int(c.get("height") or 1080),
                    "ptz": bool(c.get("ptz", False)),
                    "enabled": bool(rec.get("enabled", True)),
                    "external": True,
                    "src": str(c.get("src") or "").strip(),
                }
                self._cameras[name] = entry
                added.append(dict(entry))
            if changed:
                self._save_discovered()
        return added

    def sync_from_list(self, raw_cams: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Merge cameras from wyze-bridge /api/cameras; returns newly enabled cameras."""
        newly_enabled: list[dict[str, Any]] = []
        changed = False
        with self._lock:
            for c in sorted(raw_cams, key=lambda x: str(x.get("name", ""))):
                name = str(c.get("name") or "").strip()
                if not name:
                    continue
                model = str(c.get("model") or "WYZE")
                mac = str(c.get("mac") or name).upper()
                w, h = MODEL_RESOLUTIONS.get(model, (1920, 1080))

                if mac not in self._persisted:
                    default_enabled = (not self.allowlist) or (name.lower() in self.allowlist)
                    self._persisted[mac] = {
                        "port": self._next_free_port(),
                        "enabled": default_enabled,
                    }
                    changed = True

                rec = self._persisted[mac]
                was_present = name in self._cameras
                entry = {
                    "name": name,
                    "nickname": str(c.get("nickname") or name),
                    "mac": mac,
                    "model": model,
                    "fw": str(c.get("fw_version") or "1.0.0"),
                    "port": int(rec["port"]),
                    "width": w,
                    "height": h,
                    "ptz": model in PTZ_MODELS,
                    "wakeable": model in WAKE_MODELS,
                    "enabled": bool(rec.get("enabled", True)),
                }
                self._cameras[name] = entry
                if not was_present and entry["enabled"]:
                    newly_enabled.append(dict(entry))
            if changed:
                self._save_discovered()
        return newly_enabled

    def sync_from_wyze_bridge(self, wyze_bridge_url: str) -> list[dict[str, Any]]:
        """Fetch /api/cameras from wyze-bridge and merge into the registry."""
        with urllib.request.urlopen(f"{wyze_bridge_url.rstrip('/')}/api/cameras", timeout=5) as r:
            raw_cams = json.loads(r.read().decode("utf-8"))
        if isinstance(raw_cams, list):
            return self.sync_from_list(raw_cams)
        return []

    def set_enabled(self, cam_name: str, enabled: bool, *, auto_lease: bool = False) -> dict[str, Any] | None:
        with self._lock:
            cam = self._cameras.get(cam_name)
            if not cam:
                return None
            mac = str(cam["mac"]).upper()
            if mac in self._persisted:
                previous = self._persisted[mac]
                self._persisted[mac] = dict(previous, enabled=bool(enabled))
                if auto_lease:
                    self._persisted[mac]["auto_lease"] = True
                try:
                    self._save()
                except OSError:
                    self._persisted[mac] = previous
                    raise
            cam["enabled"] = bool(enabled)
            return dict(cam)

    def all_cameras(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(c) for c in sorted(self._cameras.values(), key=lambda x: int(x["port"]))]

    def enabled_cameras(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                dict(c)
                for c in sorted(self._cameras.values(), key=lambda x: int(x["port"]))
                if c.get("enabled", True)
            ]

    def get(self, cam_name: str) -> dict[str, Any] | None:
        with self._lock:
            cam = self._cameras.get(cam_name)
            return dict(cam) if cam else None
