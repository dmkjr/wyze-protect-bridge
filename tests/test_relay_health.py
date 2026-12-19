import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from test_onvif_bridge import SAMPLE_CAM, server
from watchdog import StreamWatchdog


class RelayHealthTest(unittest.TestCase):
    def setUp(self):
        self.wd = StreamWatchdog("http://127.0.0.1:1984")
        self.enterContext(patch.object(server, "WATCHDOG", self.wd))
        self.enterContext(patch.object(server, "PROTECT_AUDIO_AAC", True))
        self.enterContext(patch.object(server, "ONVIF_EVENTS_ENABLED", True))
        self.name = SAMPLE_CAM["name"]
        self.source = "webrtc:http://localhost:5000/source?cam=a&quality=1"

    def stream(self, count, fmt="rtsp"):
        return {"producers": [{"bytes_recv": count, "format_name": fmt}],
                "consumers": [{"user_agent": "Lavf"}]}

    def readiness(self, endpoint=None):
        health = server.get_combined_health(self.name)
        return server.compute_keystone_readiness(SAMPLE_CAM, health, endpoint)["ready"]

    def test_relay_must_advance_even_when_base_is_healthy(self):
        self.assertFalse(self.readiness())
        for i in range(3):
            payload = {self.name: self.stream(i+1, "webrtc/wyze"),
                       self.name+"_protect": self.stream(10)}
            self.assertEqual(self.wd.inspect_streams_payload(payload), [])
        self.assertFalse(self.readiness())
        self.assertTrue(server.get_combined_health(self.name)["stalled"])
        payload[self.name+"_protect"] = self.stream(20)
        self.wd.inspect_streams_payload(payload)
        # An advancing relay alone must not mask a frozen camera input.
        self.assertFalse(self.readiness())
        payload[self.name] = self.stream(4, "webrtc/wyze")
        payload[self.name+"_protect"] = self.stream(30)
        self.wd.inspect_streams_payload(payload)
        self.assertTrue(self.readiness())
        self.assertFalse(self.readiness({"configured": True, "reachable": False}))
        self.wd.inspect_streams_payload({self.name: self.stream(50)})
        self.assertFalse(self.readiness())

    def test_failed_poll_cannot_leave_green_health(self):
        self.wd.inspect_streams_payload({self.name: self.stream(10, "webrtc/wyze"),
                                         self.name+"_protect": self.stream(12)})
        self.assertTrue(self.readiness())
        with patch.object(self.wd, "ensure_rtsp_port_once"), patch(
            "watchdog.urllib.request.urlopen", side_effect=TimeoutError
        ):
            self.wd.poll_once()
        self.assertFalse(self.readiness())

    def test_unknown_or_multiple_sources_never_deleted(self):
        with patch("watchdog.urllib.request.urlopen") as request:
            for sources in [[], [{"url": "wss://temporary"}], [{"url": self.source}]*2]:
                self.wd.inspect_streams_payload({self.name: {"producers": sources}})
                self.assertFalse(self.wd.reset_stream(self.name)["ok"])
            request.assert_not_called()

    def test_refresh_keeps_original_url_and_redacts_failures(self):
        self.wd.inspect_streams_payload({self.name: {"producers": [{"url": self.source}]}})
        self.wd.inspect_streams_payload({self.name: {"producers": [
            {"url": "wss://temporary", "format_name": "webrtc/wyze"}]}})
        with patch("watchdog.urllib.request.urlopen") as request:
            self.assertTrue(self.wd.reset_stream(self.name)["ok"])
            self.assertEqual(request.call_count, 1)
            req = request.call_args.args[0]
            self.assertEqual(req.method, "PUT")
            self.assertEqual(parse_qs(urlsplit(req.full_url).query)["src"], [self.source])
            request.side_effect = OSError(self.source)
            with patch("builtins.print") as log:
                result = self.wd.reset_stream(self.name)
                self.assertFalse(result["ok"])
                self.assertNotIn(self.source, str((result, log.call_args)))

    def test_keystone_endpoint_failure_is_redacted_and_cached(self):
        url = "https://example.invalid/private-path?key=sample"
        with patch.object(server, "KEYSTONE_URL", url), patch.dict(
            server._KEYSTONE_CACHE, ts=0, reachable=True
        ), patch("urllib.request.urlopen", side_effect=TimeoutError) as request:
            status = server.check_keystone_status()
            self.assertFalse(status["reachable"])
            self.assertEqual(status["url"], "example.invalid")
            self.assertEqual(server.check_keystone_status(), status)
            request.assert_called_once()

    def test_source_disappearance_invalidates_cached_url(self):
        self.wd.inspect_streams_payload({self.name: {"producers": [{"url": self.source}]}})
        self.wd.inspect_streams_payload({})
        with patch("watchdog.urllib.request.urlopen") as request:
            self.assertFalse(self.wd.reset_stream(self.name)["ok"])
            request.assert_not_called()
