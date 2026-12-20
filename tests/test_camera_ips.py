import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_onvif_bridge import SAMPLE_CAM, server

from ops import camera_lease


class AddressTests(unittest.TestCase):
    def setUp(self):
        self.primary = dict(SAMPLE_CAM, enabled=True)
        self.remote = dict(
            self.primary, name="remote", mac="AA11BB22CC44", port=8006, ptz=False
        )
        self.other = dict(self.primary, name="shared", mac="AA11BB22CC55", port=8004)
        self.cams = [self.primary, self.remote, self.other]
        self.controller = "192.0.2.1"
        self.enterContext(
            patch.multiple(
                server,
                HOST_IP="192.0.2.9",
                PTZ_CONTROLLER=self.controller,
                PROTECT_DISCOVERY_CAMERA=self.primary["name"],
            )
        )
        self.enterContext(
            patch.object(
                server, "CAMERA_IPS", server.camera_ips("AA11BB22CC44=192.0.2.81")
            )
        )

    def test_unique_lease_only_on_controller(self):
        self.assertEqual(
            server.discovery_targets(self.cams, self.controller), self.cams[:2]
        )
        self.assertEqual(
            server.discovery_targets(self.cams, "192.0.2.2"), [self.primary, self.other]
        )
        self.assertEqual(
            server.discovery_targets(self.cams + [self.remote], self.controller),
            [self.primary],
        )
        self.assertEqual(server.discovery_targets(self.cams[1:], self.controller), [])
        for cam, ip in zip(self.cams[:2], ("192.0.2.9", "192.0.2.81"), strict=True):
            probe = server.build_probe_match(cam, "id").decode()
            self.assertIn(f"http://{ip}:{cam['port']}/onvif/device_service", probe)
            sock = Mock()
            server.send_match(sock, cam, "id", (self.controller, 3702))
            self.assertEqual(
                sock.sendmsg.call_args.args[1][0][2][4:8], server.socket.inet_aton(ip)
            )
            for action in (
                "GetServices",
                "GetCapabilities",
                "GetNetworkInterfaces",
                "GetStreamUri",
                "GetSnapshotUri",
            ):
                self.assertIn(ip, server.build_soap_response(cam, action), action)
        self.assertIn(
            "PTZ", server.build_soap_response(self.primary, "GetCapabilities")
        )

    def test_invalid_identity_or_address(self):
        for value in (
            "bad",
            "192.0.2.1",
            "192.0.2.9",
            "192.0.2.255",
            "192.0.3.2",
            "192.0.2.81,AA11BB22CC55=192.0.2.81",
            "192.0.2.81,AA11BB22CC44=192.0.2.82",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                server.camera_ips("AA11BB22CC44=" + value)

    def test_dashboard_distinguishes_lease_and_adoption(self):
        with (
            patch.dict(
                server._ACTIVE_LISTENERS, {c["name"]: object() for c in self.cams}
            ),
            patch.object(server, "DISCOVERY_READY") as ready,
            patch.object(
                server, "address_available", side_effect=lambda c: c != self.remote
            ),
        ):
            ready.is_set.return_value = True
            states = server.discovery_states(self.cams)
            self.assertEqual(states[self.primary["name"]], "Discoverable")
            self.assertEqual(states["remote"], "Waiting for virtual IP")
            self.assertEqual(states["shared"], "Needs separate IP")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inventory.json"
            record = {"endpoint": "192.0.2.81:8006", "verified": "2026-01-01"}
            path.write_text(
                json.dumps(
                    {
                        "controller": self.controller,
                        "cameras": {server.format_mac(self.remote["mac"]): record},
                    }
                )
            )
            with patch.dict(os.environ, PROTECT_ADOPTIONS_FILE=str(path)):
                data = server.adoption_records()
                self.assertEqual(
                    server.adoption_date(self.remote, data), record["verified"]
                )
                self.assertIsNone(
                    server.adoption_date(dict(self.remote, port=9000), data)
                )
                with patch.object(server, "PTZ_CONTROLLER", "192.0.2.2"):
                    self.assertEqual(server.adoption_records(), {})

    def test_dhcp_renewal_must_keep_address_and_network(self):
        cfg = {
            "controller": self.controller,
            "dhcp": self.controller,
            "primary": "192.0.2.9",
        }
        env = {
            "serverid": self.controller,
            "ip": "192.0.2.81",
            "subnet": "255.255.255.0",
            "lease": "3600",
        }
        self.assertEqual(camera_lease.validate(cfg, env, env["ip"]), (env["ip"], 3600))
        for change in (
            {"ip": "192.0.2.82"},
            {"ip": cfg["primary"]},
            {"lease": "0"},
            {"serverid": "192.0.2.30"},
            {"subnet": "255.255.0.0"},
        ):
            with self.assertRaises(ValueError):
                camera_lease.validate(cfg, dict(env, **change), env["ip"])
