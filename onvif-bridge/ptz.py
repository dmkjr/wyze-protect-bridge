"""ONVIF PTZ backend, preset persistence, and Wyze Cloud PTZ dispatcher."""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from typing import Any

STATE_JSON = os.getenv("STATE_JSON", "/wyze-config/wyze-bridge.state.json")
PRESETS_JSON = os.getenv("PTZ_PRESETS_JSON", "/wyze-config/ptz-presets.json")
PTZ_MIN_INTERVAL = float(os.getenv("PTZ_MIN_INTERVAL", "0.6"))


class PtzController:
    """Manages PTZ state, rate-limited movement dispatch, and persistent presets."""

    def __init__(
        self,
        state_json: str = STATE_JSON,
        presets_json: str = PRESETS_JSON,
        min_interval: float = PTZ_MIN_INTERVAL,
    ) -> None:
        self.state_json = state_json
        self.presets_json = presets_json
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._last_move: dict[str, float] = {}
        self._positions: dict[str, tuple[float, float]] = {}
        self._presets: dict[str, dict[str, dict[str, Any]]] = self._load_presets()

    def _load_presets(self) -> dict[str, dict[str, dict[str, Any]]]:
        try:
            if os.path.isfile(self.presets_json):
                with open(self.presets_json, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
        return {}

    def _save_presets(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.presets_json) or ".", exist_ok=True)
            with open(self.presets_json, "w", encoding="utf-8") as f:
                json.dump(self._presets, f, indent=2)
        except OSError:
            pass

    def get_position(self, cam_name: str) -> tuple[float, float]:
        with self._lock:
            return self._positions.get(cam_name, (0.0, 0.0))

    def get_presets(self, cam_name: str) -> list[dict[str, Any]]:
        with self._lock:
            cam_presets = self._presets.get(cam_name, {})
            return [
                {"token": tok, "name": info.get("name", tok), "pan": info.get("pan", 0.0), "tilt": info.get("tilt", 0.0)}
                for tok, info in sorted(cam_presets.items())
            ]

    def set_preset(self, cam_name: str, name: str = "", token: str = "", *, position: tuple[float, float] | None = None) -> str:
        with self._lock:
            cam_presets = self._presets.setdefault(cam_name, {})
            if not token:
                for idx in range(1, 5):
                    cand = str(idx)
                    if cand not in cam_presets:
                        token = cand
                        break
                else:
                    token = "1"
            pan, tilt = position or self._positions.get(cam_name, (0.0, 0.0))
            cam_presets[token] = {
                "name": name or f"Preset {token}",
                "pan": round(pan, 3),
                "tilt": round(tilt, 3),
            }
            self._save_presets()
            return token

    def remove_preset(self, cam_name: str, token: str) -> bool:
        with self._lock:
            cam_presets = self._presets.get(cam_name, {})
            if token in cam_presets:
                del cam_presets[token]
                self._save_presets()
                return True
            return False

    def move(
        self,
        cam_name: str,
        mac: str,
        model: str,
        pan: float = 0.0,
        tilt: float = 0.0,
        home: bool = False,
        preset_token: str = "",
        force: bool = False,
    ) -> dict[str, Any]:
        """Rate-limited PTZ move/home/preset command dispatched to Wyze Cloud API."""
        now = time.monotonic()
        with self._lock:
            last = self._last_move.get(cam_name, 0.0)
            if not force and not home and not preset_token and (now - last) < self.min_interval:
                return {"ok": True, "debounced": True}
            self._last_move[cam_name] = now

            cur_pan, cur_tilt = self._positions.get(cam_name, (0.0, 0.0))
            if home:
                new_pan, new_tilt = 0.0, 0.0
            elif preset_token and preset_token in self._presets.get(cam_name, {}):
                p = self._presets[cam_name][preset_token]
                new_pan, new_tilt = float(p.get("pan", 0.0)), float(p.get("tilt", 0.0))
            else:
                new_pan = max(-1.0, min(1.0, cur_pan + pan * 0.25))
                new_tilt = max(-1.0, min(1.0, cur_tilt + tilt * 0.25))
            self._positions[cam_name] = (new_pan, new_tilt)

        return self._dispatch_wyze_cloud(
            mac=mac,
            model=model,
            pan=pan,
            tilt=tilt,
            home=home,
            preset_token=preset_token,
        )

    def _dispatch_wyze_cloud(
        self,
        mac: str,
        model: str,
        pan: float,
        tilt: float,
        home: bool = False,
        preset_token: str = "",
    ) -> dict[str, Any]:
        try:
            with open(self.state_json, "r", encoding="utf-8") as f:
                state = json.load(f)
            auth = state.get("auth") or {}
            token = auth.get("access_token")
            phone_id = auth.get("phone_id") or "wyze-protect-bridge"
            if not token:
                return {"ok": False, "error": "no access_token in state.json"}

            if home:
                action_key = "reset_rotation"
                params: dict[str, Any] = {}
            elif preset_token:
                action_key = "cruise_point"
                params = {"cruise_point": str(preset_token)}
            else:
                action_key = "ptz_move"
                params = {
                    "pan": round(max(-1.0, min(1.0, pan)), 2),
                    "tilt": round(max(-1.0, min(1.0, tilt)), 2),
                }

            payload = {
                "phone_id": phone_id,
                "app_name": "com.hualai",
                "app_version": "3.26.0.19",
                "app_ver": "com.hualai___3.26.0.19",
                "sc": "a626948714654991afd3c0dbd7cdb901",
                "sv": "c86fa16fc99d4d6580f82ef3b942e586",
                "ts": int(time.time() * 1000),
                "access_token": token,
                "provider_key": model,
                "instance_id": mac,
                "action_key": action_key,
                "action_params": params,
                "custom_string": "",
            }
            req = urllib.request.Request(
                "https://api.wyzecam.com/app/v2/auto/run_action",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "wyze_ios_3.26.0.19",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                body = resp.read().decode("utf-8", errors="ignore")
                print(
                    f"[ptz] {mac} {action_key} {params} -> {resp.status} {body[:160]}",
                    flush=True,
                )
                return {"ok": resp.status == 200, "action": action_key, "response": body}
        except Exception as ex:
            print(f"[ptz] error for {mac}: {ex}", flush=True)
            return {"ok": False, "error": str(ex)}
