import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from test_onvif_bridge import SAMPLE_CAM, server

from ops.auto_discovery import actions, read_registry
from ops.prepare_auto import plan


class AutoDiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "registry.json"
        self.reg = server.CameraRegistry(str(self.path))
        self.fleet = [
            dict(
                SAMPLE_CAM,
                mac=f"AA11BB22CC{i:02d}",
                name=f"cam{i}",
                port=8000 + i,
                ptz=False,
            )
            for i in (1, 2, 3, 4, 6)
        ]
        self.reg.seed_static(self.fleet)
        self.reg.set_enabled("cam3", False)
        self.policy = plan(
            self.rows(),
            {"primary": "127.0.0.1", "controller": "127.0.0.2", "rtsp": 8555},
            [8002, 8006],
            [8004],
        )
        self.enterContext(
            patch.multiple(
                server,
                REGISTRY=self.reg,
                AUTO_POLICY=self.policy,
                PTZ_CONTROLLER="127.0.0.2",
                PTZ_DASHBOARD_IP="127.0.0.1",
                HOST_IP="127.0.0.1",
                PROTECT_DISCOVERY_CAMERA="cam2",
                CAMERA_IPS={"AA11BB22CC06": "127.0.0.6"},
                AUTO_ADDRESSES={},
                _ACTIVE_LISTENERS={},
                ONVIF_AUTH_REQUIRED=False,
            )
        )
        self.enterContext(patch.object(server.WATCHDOG, "ensure_protect_streams"))

    def rows(self):
        return read_registry(self.path)

    def test_only_explicit_and_bootstrap_leases(self):
        self.assertEqual(actions(self.policy, self.rows()), [("start", 8004)])
        self.reg.set_enabled("cam3", True, auto_lease=True)
        self.assertEqual(
            sorted(actions(self.policy, self.rows())),
            [("start", 8003), ("start", 8004)],
        )
        reloaded = server.CameraRegistry(str(self.path))
        reloaded.seed_static(self.fleet)
        self.assertTrue(reloaded.lease_requested(reloaded.get("cam3")))
        self.assertFalse(reloaded.lease_requested(reloaded.get("cam1")))
        self.assertEqual(server.camera_host(self.reg.get("cam2")), "127.0.0.1")
        self.assertEqual(server.camera_host(self.reg.get("cam6")), "127.0.0.6")
        self.reg.set_enabled("cam3", False, auto_lease=True)
        self.assertIn(("stop", 8003), actions(self.policy, self.rows()))

    def test_vendor_prefixed_identity_is_matched_in_full(self):
        rows = self.rows()
        rows["AB_CAM_AA11BB22CC03"] = rows.pop("AA11BB22CC03")
        policy = plan(rows, self.policy, [8002, 8006], [8004])
        rows["AB_CAM_AA11BB22CC03"].update(auto_lease=True, enabled=True)
        self.assertIn(("start", 8003), actions(policy, rows))
        rows["AA11BB22CC03"] = rows.pop("AB_CAM_AA11BB22CC03")
        self.assertNotIn(("start", 8003), actions(policy, rows))

    def test_read_only_seed_keeps_inventory(self):
        reg = server.CameraRegistry(str(Path(self.folder.name) / "readonly.json"))
        with patch.object(reg, "_save", side_effect=OSError):
            reg.seed_static(self.fleet)
            self.assertEqual(len(reg.all_cameras()), len(self.fleet))

    def test_reject_conflicts(self):
        rows = self.rows()
        rows["AA11BB22CC04"]["port"] = 8002
        self.assertEqual(actions(self.policy, rows), [])
        with self.assertRaises(ValueError):
            actions(dict(self.policy, ports={"AA11BB22CC04": 8006}), rows)
        with (
            patch.object(self.reg, "_save", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.reg.set_enabled("cam3", True, auto_lease=True)
        self.assertFalse(self.reg.get("cam3")["enabled"])
        self.assertFalse(self.reg.lease_requested(self.reg.get("cam3")))

    def test_live_dashboard_toggle_and_late_lease(self):
        with server.ThreadedTCPServer(
            ("127.0.0.1", 0), server.make_dashboard_handler()
        ) as web:
            self.enterContext(
                patch.object(server, "DASHBOARD_PORT", web.server_address[1])
            )
            threading.Thread(target=web.serve_forever, daemon=True).start()

            def request(value, origin=True):
                conn = http.client.HTTPConnection(*web.server_address, timeout=3)
                headers = {"Content-Type": "application/json"}
                if origin:
                    headers["Origin"] = f"http://127.0.0.1:{web.server_address[1]}"
                conn.request(
                    "POST",
                    "/api/cameras/cam3/onvif",
                    json.dumps({"enabled": value}),
                    headers,
                )
                result = conn.getresponse()
                result.read()
                conn.close()
                return result.status

            try:
                self.assertEqual(request(True, False), 403)
                self.assertEqual(request("false"), 400)
                with patch.object(server, "lease_address", return_value=None):
                    self.assertEqual(request(True), 200)
                    self.assertIn(("start", 8003), actions(self.policy, self.rows()))
                    self.assertNotIn("cam3", server._ACTIVE_LISTENERS)
                    cam = self.reg.get("cam3")
                    self.assertIsNone(server.camera_host(cam))
                    for action in ("GetStreamUri", "GetSnapshotUri"):
                        self.assertTrue(
                            server.build_soap_response(cam, action).startswith(
                                "<s:Fault>"
                            )
                        )
                    with self.assertRaises(ValueError):
                        server.build_probe_match(cam, "id")
                    self.assertEqual(
                        server.discovery_states([cam])["cam3"],
                        "Requesting DHCP address",
                    )
                with (
                    patch.object(server, "lease_address", return_value="192.0.2.43"),
                    patch.object(server, "ThreadedTCPServer") as listener,
                    patch.object(server.WATCHDOG, "set_camera_stream", return_value={"ok": True}),
                ):
                    self.assertTrue(server.start_onvif_listener(cam))
                    self.assertEqual(listener.call_args.args[0], ("192.0.2.43", 8003))
                    self.assertFalse(server.start_onvif_listener(cam))
                    self.assertEqual(request(False), 200)
                    self.assertNotIn("cam3", server._ACTIVE_LISTENERS)
                    self.assertIn(("stop", 8003), actions(self.policy, self.rows()))
            finally:
                web.shutdown()
