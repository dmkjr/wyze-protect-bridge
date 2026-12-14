"""ONVIF PullPoint EventService for motion and doorbell triggers in UniFi Protect."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from xml.sax.saxutils import escape as xml_escape


@dataclass
class Subscription:
    sub_id: str
    cam_name: str
    expires_at: float
    queue: list[dict[str, Any]] = field(default_factory=list)
    cond: threading.Condition = field(default_factory=threading.Condition)


class EventManager:
    """Manages ONVIF PullPoint subscriptions and per-camera motion/doorbell states."""

    def __init__(self, hold_seconds: float = 15.0, sub_ttl: float = 600.0) -> None:
        self.hold_seconds = hold_seconds
        self.sub_ttl = sub_ttl
        self._lock = threading.Lock()
        self._subs: dict[str, Subscription] = {}
        self._motion_state: dict[str, bool] = {}
        self._doorbell_state: dict[str, bool] = {}
        self._last_event_at: dict[str, float] = {}
        self._event_counts: dict[str, int] = {}

    def create_subscription(self, cam_name: str, ttl: float | None = None) -> Subscription:
        sub_id = f"sub-{uuid.uuid4().hex[:12]}"
        sub = Subscription(
            sub_id=sub_id,
            cam_name=cam_name,
            expires_at=time.monotonic() + (ttl or self.sub_ttl),
        )
        # Seed initial synchronization state so Protect immediately knows current motion state
        with self._lock:
            self._prune_expired_locked()
            self._subs[sub_id] = sub
            cur_motion = self._motion_state.get(cam_name, False)
        sub.queue.append(self._make_event(cam_name, "motion", cur_motion, property_op="Initialized"))
        return sub

    def renew_subscription(self, sub_id: str, ttl: float | None = None) -> float | None:
        with self._lock:
            sub = self._subs.get(sub_id)
            if not sub:
                return None
            sub.expires_at = time.monotonic() + (ttl or self.sub_ttl)
            return sub.expires_at

    def unsubscribe(self, sub_id: str) -> bool:
        with self._lock:
            sub = self._subs.pop(sub_id, None)
        if sub:
            with sub.cond:
                sub.cond.notify_all()
            return True
        return False

    def set_sync_point(self, sub_id: str) -> bool:
        with self._lock:
            sub = self._subs.get(sub_id)
            if not sub:
                return False
            cur_motion = self._motion_state.get(sub.cam_name, False)
        with sub.cond:
            sub.queue.append(
                self._make_event(sub.cam_name, "motion", cur_motion, property_op="Initialized")
            )
            sub.cond.notify_all()
        return True

    def trigger_event(
        self,
        cam_name: str,
        kind: str = "motion",
        active: bool = True,
        auto_clear: bool = True,
    ) -> dict[str, Any]:
        """Push a motion or doorbell event to all PullPoint subscribers for cam_name."""
        kind_norm = "doorbell" if kind.lower() in ("doorbell", "ring", "button") else "motion"
        evt = self._make_event(cam_name, kind_norm, bool(active), property_op="Changed")

        with self._lock:
            if kind_norm == "doorbell":
                self._doorbell_state[cam_name] = bool(active)
            else:
                self._motion_state[cam_name] = bool(active)
            if active:
                self._last_event_at[cam_name] = time.time()
                self._event_counts[cam_name] = self._event_counts.get(cam_name, 0) + 1
            subs = [s for s in self._subs.values() if s.cam_name == cam_name]

        for sub in subs:
            with sub.cond:
                sub.queue.append(evt)
                sub.cond.notify_all()

        if active and auto_clear and self.hold_seconds > 0:
            timer = threading.Timer(
                self.hold_seconds,
                self.trigger_event,
                kwargs={"cam_name": cam_name, "kind": kind_norm, "active": False, "auto_clear": False},
            )
            timer.daemon = True
            timer.start()

        return {
            "ok": True,
            "camera": cam_name,
            "kind": kind_norm,
            "active": bool(active),
            "subscribers": len(subs),
        }

    def pull_messages(
        self, sub_id: str, timeout: float = 5.0, message_limit: int = 10
    ) -> list[dict[str, Any]]:
        """Long-poll for queued events on sub_id up to timeout seconds."""
        with self._lock:
            sub = self._subs.get(sub_id)
        if not sub:
            return []

        wait_s = max(0.0, min(float(timeout), 30.0))
        with sub.cond:
            if not sub.queue and wait_s > 0:
                sub.cond.wait(timeout=wait_s)
            batch = sub.queue[: max(1, message_limit)]
            del sub.queue[: len(batch)]
            return batch

    def get_camera_event_status(self, cam_name: str) -> dict[str, Any]:
        with self._lock:
            sub_count = sum(1 for s in self._subs.values() if s.cam_name == cam_name)
            return {
                "motion": bool(self._motion_state.get(cam_name, False)),
                "doorbell": bool(self._doorbell_state.get(cam_name, False)),
                "subscribers": sub_count,
                "total_events": self._event_counts.get(cam_name, 0),
                "last_event_at": self._last_event_at.get(cam_name, 0.0),
            }

    def _prune_expired_locked(self) -> None:
        now = time.monotonic()
        expired = [sid for sid, s in self._subs.items() if s.expires_at < now]
        for sid in expired:
            self._subs.pop(sid, None)

    @staticmethod
    def _make_event(
        cam_name: str, kind: str, active: bool, property_op: str = "Changed"
    ) -> dict[str, Any]:
        return {
            "camera": cam_name,
            "kind": kind,
            "active": bool(active),
            "property_op": property_op,
            "utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

    @staticmethod
    def format_notification_xml(evt: dict[str, Any]) -> str:
        """Render a single event dict as an ONVIF wsnt:NotificationMessage XML fragment."""
        cam = xml_escape(str(evt["camera"]))
        utc = xml_escape(str(evt["utc"]))
        op = xml_escape(str(evt.get("property_op", "Changed")))
        val = "true" if evt.get("active") else "false"

        if evt.get("kind") == "doorbell":
            topic = "tns1:Device/Trigger/DigitalInput"
            source_name, source_val = "InputToken", f"Doorbell_{cam}"
            data_name = "LogicalState"
        else:
            topic = "tns1:RuleEngine/CellMotionDetector/Motion"
            source_name, source_val = "VideoSourceConfigurationToken", f"VSC_{cam}"
            data_name = "IsMotion"

        return (
            "<wsnt:NotificationMessage>"
            '<wsnt:Topic Dialect="http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet">'
            f"{topic}</wsnt:Topic>"
            "<wsnt:Message>"
            f'<tt:Message UtcTime="{utc}" PropertyOperation="{op}">'
            f'<tt:Source><tt:SimpleItem Name="{source_name}" Value="{source_val}"/></tt:Source>'
            f'<tt:Data><tt:SimpleItem Name="{data_name}" Value="{val}"/></tt:Data>'
            "</tt:Message>"
            "</wsnt:Message>"
            "</wsnt:NotificationMessage>"
        )

    @staticmethod
    def iso_utc(offset_seconds: float = 0.0) -> str:
        dt = datetime.now(timezone.utc) + timedelta(seconds=offset_seconds)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
