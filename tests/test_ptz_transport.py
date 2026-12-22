import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from test_onvif_bridge import SAMPLE_CAM, server

OK = {"status": "ok", "camera": SAMPLE_CAM["name"]}
POS = dict(OK, position={"horizontal": 180, "vertical": 90})


class TransportTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(server, "PTZ_URL", server.WYZE_BRIDGE_URL))
        self.request = self.enterContext(patch.object(server, "ptz_request"))
        reg = server.CameraRegistry(str(Path(__file__).parent / "_ptz_registry.json"))
        self.enterContext(patch.object(server, "REGISTRY", reg))
        self.addCleanup(lambda: Path(server.REGISTRY.registry_file).unlink(missing_ok=True))
        reg.seed_static([
            dict(SAMPLE_CAM, enabled=True),
            dict(SAMPLE_CAM, name="other", port=8003, enabled=True),
        ])

    def invert_direct_camera(self):
        name = SAMPLE_CAM["name"]
        self.enterContext(patch.object(server, "PAN3_CAMERAS", {name}))
        self.enterContext(patch.object(server, "PAN3_INVERT_PTZ", {name}))
        self.enterContext(patch.dict(server.MOTORS, {}, clear=True))
        return self.enterContext(patch.object(server.Motor, "call"))

    def test_inverted_direct_arrows_and_limits(self):
        motor = self.invert_direct_camera()
        for x, y, h, v in [(0.5, 0, 358, 101), (-0.5, 0, 342, 101),
                           (0, 0.5, 350, 109), (0, -0.5, 350, 93), (1, 1, 359, 116)]:
            with self.subTest(x=x, y=y):
                motor.side_effect = [{"horizontal": 350, "vertical": 101}, True]
                server.send_wyze_ptz(SAMPLE_CAM, x, y)
                motor.assert_called_with({"action": "goto", "horizontal": h, "vertical": v})
        self.enterContext(patch.object(server.threading, "Thread"))
        for action, field in [("ContinuousMove", "Velocity"), ("RelativeMove", "Translation")]:
            motor.side_effect = [POS["position"], True]
            root = ET.fromstring(
                f'<{action} xmlns:tt="{server.TT_NS}"><{field}>'
                f'<tt:PanTilt x="-1" y="1"/></{field}></{action}>'
            )
            self.assertIn(action + "Response", server.build_soap_response(SAMPLE_CAM, action, root))
            step = 6 if action == "ContinuousMove" else 15
            motor.assert_called_with({"action": "goto", "horizontal": 180-step, "vertical": 90+step})
        self.request.assert_not_called()

    def test_measured_pan3_resolution_is_opt_in(self):
        with patch.object(server, "PAN3_1080P", {SAMPLE_CAM["name"]}):
            profiles = server.build_soap_response(SAMPLE_CAM, "GetProfiles")
            self.assertIn("<tt:Height>1080</tt:Height>", profiles)
            self.assertEqual(server.camera_resolution(dict(SAMPLE_CAM, name="other")), (1920, 1440))
            self.assertEqual(server.camera_resolution(dict(SAMPLE_CAM, model="HL_CAM4")), (1920, 1440))

    def test_stop_during_position_read_prevents_late_move(self):
        motor = self.invert_direct_camera()
        def cancel(cmd):
            self.assertIsNone(cmd)
            server.replace_motion(SAMPLE_CAM["name"])
            return POS["position"]
        motor.side_effect = cancel
        server.continuous_move(SAMPLE_CAM, 1, 0, None)
        motor.assert_called_once_with(None)

    def test_first_pan_step_clears_deadband_and_repeats_keep_speed(self):
        motor = self.invert_direct_camera()
        motor.side_effect = [POS["position"], True] * 5
        with patch.object(server.threading, "Thread") as thread:
            server.continuous_move(SAMPLE_CAM, .5, 0, None)
            motor.assert_called_with({"action": "goto", "horizontal": 186, "vertical": 90})
            args = thread.call_args.kwargs["args"]
            with patch.object(args[3], "wait", return_value=False):
                server.repeat_joystick(*args)
            motor.assert_called_with({"action": "goto", "horizontal": 183, "vertical": 90})
            server.continuous_move(SAMPLE_CAM, -.75, .5, None)
            motor.assert_called_with({"action": "goto", "horizontal": 174, "vertical": 93})

    def test_dashboard_motion_cancelled_during_position_read(self):
        motor = self.invert_direct_camera()

        def cancel(cmd):
            server.replace_motion(SAMPLE_CAM["name"])
            return POS["position"]

        motor.side_effect = cancel
        server.send_wyze_ptz(SAMPLE_CAM, .5, 0)
        motor.assert_called_once_with(None)

    def test_busy_dashboard_move_cannot_supersede_pending_stop(self):
        self.invert_direct_camera()
        name = SAMPLE_CAM["name"]
        pending = server.replace_motion(name)
        with server.PTZ_LOCKS.setdefault(name, server.threading.Lock()):
            with self.assertRaises(server.PTZError):
                server.send_wyze_ptz(SAMPLE_CAM, .5, 0)
        self.assertFalse(pending.is_set())

    def test_direct_tap_and_stop_cancel_repeats(self):
        motor = self.invert_direct_camera()
        motor.side_effect = [POS["position"], True, True]
        with patch.object(server.threading, "Thread") as thread:
            server.continuous_move(SAMPLE_CAM, -0.01, 0, "PT1S")
        motor.assert_called_with({"action": "goto", "horizontal": 179, "vertical": 90})
        server.send_wyze_ptz(SAMPLE_CAM, 0, 0)
        server.repeat_joystick(*thread.call_args.kwargs["args"])
        motor.assert_called_with({"action": "move", "direction": "stop"})
        self.assertEqual(motor.call_count, 3)

    def test_direct_hold_bounded_and_superseded(self):
        motor = self.invert_direct_camera()
        motor.side_effect = [POS["position"], True] * 5
        with patch.object(server.threading, "Thread") as thread:
            server.continuous_move(SAMPLE_CAM, -1, 0, None)
            old = thread.call_args.kwargs["args"]
            server.continuous_move(SAMPLE_CAM, 1, 0, None)
            latest = thread.call_args.kwargs["args"]
        server.repeat_joystick(*old)
        self.assertEqual(motor.call_count, 4)
        with patch.object(latest[3], "wait", return_value=False):
            server.repeat_joystick(*latest)
        self.assertEqual(motor.call_count, 10)
        motor.assert_called_with({"action": "goto", "horizontal": 186, "vertical": 90})

    def test_invalid_timeout_and_limit(self):
        motor = self.invert_direct_camera()
        for timeout in ["PT0S", "PTNaNS", "invalid"]:
            with self.assertRaises(server.PTZError):
                server.continuous_move(SAMPLE_CAM, 1, 0, timeout)
        motor.assert_not_called()
        motor.return_value = {"horizontal": 359, "vertical": 90}
        server.continuous_move(SAMPLE_CAM, 1, 0, None)
        motor.assert_called_once_with(None)

    def test_idle_refresh_only_reads_existing_free_session(self):
        import pan3
        m = pan3.Motor("AA11BB22CC33")
        with patch.object(pan3.subprocess, "Popen") as spawn:
            m.keep_warm()
            with patch.object(m, "process") as proc:
                proc.poll.return_value = 0
                m.keep_warm()
                proc.poll.return_value = None
                with m.lock:
                    m.keep_warm()
                proc.stdin.write.assert_not_called()
                with patch.object(pan3.select, "select", return_value=([], [], [])) as select:
                    with self.assertRaises(pan3.MotorError):
                        m.keep_warm()
                    select.assert_called_once_with([proc.stdout], [], [], 0.5)
                proc.stdin.write.assert_called_once_with(b'{"action": "position"}\n')
                self.assertIsNone(m.process)
                self.assertFalse(m.lock.locked())
            spawn.assert_not_called()

    def test_warm_loop_stops_on_listener_replacement(self):
        name = SAMPLE_CAM["name"]
        listener = object()
        self.invert_direct_camera()
        with patch.dict(server._ACTIVE_LISTENERS, {name: listener}), patch.object(
            server, "PAN3_KEEP_WARM", {name}
        ), patch.object(server.Motor, "keep_warm", side_effect=server.MotorError) as read:
            def tick(seconds):
                self.assertLess(seconds, 120)
                if read.called:
                    server._ACTIVE_LISTENERS[name] = object()

            server.Motor.call.return_value = POS["position"]
            with patch.object(server.time, "sleep", side_effect=tick):
                server.probe_ptz(dict(SAMPLE_CAM), listener)
            read.assert_called_once_with()

    def test_idle_reconnect_never_replays_writes(self):
        import pan3
        m = pan3.Motor("AA11BB22CC33")
        with patch.object(m, "process") as proc, patch.object(m, "_exchange") as exchange:
            proc.poll.return_value = None
            exchange.side_effect = [pan3.MotorError(), POS["position"], pan3.MotorError()]
            self.assertEqual(m.call(None), POS["position"])
            with self.assertRaises(pan3.MotorError):
                m.call({"action": "home"})
            self.assertEqual(exchange.call_count, 3)

    def test_inversion_preserves_presets_and_maps_absolute_status(self):
        motor = self.invert_direct_camera()
        motor.return_value = {"horizontal": 359, "vertical": 0}
        status = server.build_soap_response(SAMPLE_CAM, "GetStatus")
        self.assertIn('x="1.00000" y="-1.00000"', status)
        server.absolute_move(SAMPLE_CAM, 1, -1)
        target = {"action": "goto", "horizontal": 359, "vertical": 0}
        motor.assert_called_with(target)
        saved = {"token": "1", "name": "Desk", "pan": -1, "tilt": 1}
        with patch.object(server.PTZ_CTRL, "get_presets", return_value=[saved]):
            reply = server.build_soap_response(SAMPLE_CAM, "GetPresets")
            self.assertIn('x="1.00" y="-1.00"', reply)
            motor.reset_mock()
            server.goto_preset(SAMPLE_CAM, "1")
            motor.assert_called_once_with(target)
            self.assertEqual(saved["pan"], -1)
        with patch.object(server.PTZ_CTRL, "set_preset", return_value="1") as store:
            server.build_soap_response(SAMPLE_CAM, "SetPreset")
            self.assertEqual(store.call_args.kwargs["position"], (-1, 1))
        self.assertEqual(server.ptz_sign("different_camera"), 1)
        with patch.object(server, "PAN3_CAMERAS", set()):
            self.assertEqual(server.ptz_sign(SAMPLE_CAM["name"]), 1)

    def test_move_bounded_and_diagonal(self):
        self.request.side_effect = [POS, OK]
        root = ET.fromstring(
            f'<Velocity xmlns:tt="{server.TT_NS}"><tt:PanTilt x="1" y="-1"/></Velocity>'
        )
        body = ET.Element("Body")
        body.append(root)
        reply = server.build_soap_response(SAMPLE_CAM, "ContinuousMove", body)
        self.assertIn("ContinuousMoveResponse", reply)
        self.request.assert_called_with("/dayroom_cam/ptz", {
            "action": "goto", "horizontal": 165, "vertical": 105,
        })

    def test_stop_and_home_reach_controller(self):
        self.request.return_value = OK
        for action, cmd in (("Stop", {"action": "move", "direction": "stop"}),
                            ("GotoHomePosition", {"action": "home"})):
            self.assertIn(action + "Response", server.build_soap_response(SAMPLE_CAM, action))
            self.request.assert_called_with("/dayroom_cam/ptz", cmd)

    def test_failed_stop_is_fault(self):
        self.request.return_value = {"status": "error"}
        reply = server.build_soap_response(SAMPLE_CAM, "Stop")
        self.assertIn("s:Fault", reply)
        ET.fromstring(server.soap_wrap(reply))

    def test_status_uses_actual_position(self):
        self.request.return_value = dict(OK, position={"horizontal": 359, "vertical": 0})
        reply = server.build_soap_response(SAMPLE_CAM, "GetStatus")
        self.assertIn('x="-1.00000" y="1.00000"', reply)
        self.assertNotIn("IDLE", reply)

    def test_other_camera_cannot_receive_command(self):
        with patch.object(server, "PTZ_URL", "http://127.0.0.1:5001"):
            self.request.return_value = [dict(SAMPLE_CAM, mac="001122334455")]
            with self.assertRaises(server.PTZError):
                server.send_wyze_ptz(SAMPLE_CAM, 1, 0)
            self.request.assert_called_once_with("")

    def test_invalid_input_never_moves(self):
        for value in ("NaN", "inf", 2, None):
            with self.assertRaises(server.PTZError):
                server.send_wyze_ptz(SAMPLE_CAM, value, 0)
        self.request.assert_not_called()

    def test_no_cloud_fallback(self):
        error = HTTPError("http://localhost", 501, "unsupported", {}, None)
        with patch.object(server, "ptz_request", self.real_request), patch.object(
            server.urllib.request, "urlopen", side_effect=error
        ) as send:
            self.assertIn("TUTK", server.build_soap_response(SAMPLE_CAM, "GetStatus"))
            send.assert_called_once()

    real_request = staticmethod(server.ptz_request)

    def test_protect_discovery_is_scoped_and_unambiguous(self):
        fleet = [dict(SAMPLE_CAM, name="other", port=8001), SAMPLE_CAM]
        controller = "192.0.2.1"
        with patch.object(server, "PTZ_CONTROLLER", controller), patch.object(
            server, "PROTECT_DISCOVERY_CAMERA", SAMPLE_CAM["name"]
        ):
            self.assertEqual(server.discovery_targets(fleet, controller), [SAMPLE_CAM])
            self.assertEqual(server.discovery_targets(fleet, "192.0.2.2"), fleet)
            self.assertEqual(server.discovery_targets(fleet[:1], controller), [])
            self.assertEqual(server.discovery_targets(fleet + [SAMPLE_CAM], controller), [])
        with patch.object(server, "PROTECT_DISCOVERY_CAMERA", ""):
            self.assertEqual(server.discovery_targets(fleet, controller), fleet)

    def test_direct_ptz_advertised_before_motor_is_ready(self):
        cam = dict(SAMPLE_CAM, ptz=True)
        with patch.dict(server._ACTIVE_LISTENERS, {}, clear=True), patch.object(
            server, "ThreadedTCPServer"
        ), patch.object(server.threading, "Thread"), patch.object(
            server, "PAN3_CAMERAS", {cam["name"]}
        ):
            self.assertTrue(server.start_onvif_listener(cam))
            self.assertIn("PTZConfiguration", server.build_soap_response(cam, "GetProfiles"))
            self.assertIn("/onvif/ptz_service", server.build_soap_response(cam, "GetCapabilities"))
            with patch.object(server, "position", side_effect=server.PTZError("offline")), patch.object(
                server.time, "sleep"
            ):
                server.probe_ptz(cam)
                self.assertTrue(cam["ptz"])
                self.assertIn("Fault", server.build_soap_response(cam, "GetStatus"))
            other = dict(cam, name="other", port=8003)
            self.assertTrue(server.start_onvif_listener(other))
            self.assertFalse(other["ptz"])

    def test_probe_requires_valid_position(self):
        cam = dict(SAMPLE_CAM, ptz=False)
        self.request.return_value = OK
        with patch.object(server.time, "sleep"), patch("builtins.print"):
            server.probe_ptz(cam)
        self.assertFalse(cam["ptz"])
        self.request.return_value = POS
        server.probe_ptz(cam)
        self.assertTrue(cam["ptz"])

    def test_direct_pan3_access_and_stop(self):
        with patch.object(server, "PAN3_CAMERAS", {"dayroom_cam"}), patch.object(
            server, "PTZ_CONTROLLER", "192.0.2.1"
        ), patch.object(server, "ONVIF_AUTH_REQUIRED", False), patch.dict(
            server.MOTORS, {}, clear=True
        ), patch.object(server.Motor, "call", return_value=True) as call:
            self.assertFalse(server.motor_access(SAMPLE_CAM, "192.0.2.2"))
            self.assertTrue(server.motor_access(SAMPLE_CAM, "192.0.2.1"))
            server.send_wyze_ptz(SAMPLE_CAM, 0, 0)
            call.assert_called_once_with({"action": "move", "direction": "stop"})
            with self.assertRaises(server.PTZError):
                server.ptz_path(dict(SAMPLE_CAM, mac="001122334455"))
            self.request.assert_not_called()

    def test_dashboard_prepare_only_reads_an_authorized_motor(self):
        import json
        import threading
        import urllib.request

        cam = dict(SAMPLE_CAM, ptz=True)
        with server.ThreadedTCPServer(("127.0.0.1", 0), server.make_dashboard_handler([cam])) as http:
            port = http.server_address[1]
            for key, value in {
                "PAN3_CAMERAS": {cam["name"]}, "PTZ_CONTROLLER": "192.0.2.1",
                "ONVIF_AUTH_REQUIRED": False, "HOST_IP": "127.0.0.1",
                "DASHBOARD_PORT": port, "PTZ_DASHBOARD_IP": "127.0.0.1",
            }.items():
                self.enterContext(patch.object(server, key, value))
            self.enterContext(patch.dict(server.MOTORS, {}, clear=True))
            call = self.enterContext(patch.object(server.Motor, "call", return_value=POS["position"]))
            base = f"http://127.0.0.1:{port}"

            def post(data, origin=base, route="ptz"):
                req = urllib.request.Request(
                    base + "/api/" + route + "/" + cam["name"], data=json.dumps(data).encode(),
                    headers={"Content-Type": "application/json", "Origin": origin},
                )
                with urllib.request.urlopen(req, timeout=3) as result:
                    return json.load(result)

            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                with self.assertRaises(HTTPError) as denied:
                    post({"prepare": True}, "http://example.invalid")
                self.assertEqual(denied.exception.code, 403)
                with self.assertRaises(HTTPError) as invalid:
                    post({"prepare": True, "pan": 1})
                self.assertEqual(invalid.exception.code, 400)
                call.assert_not_called()
                self.assertEqual(post({"prepare": True}), {"ok": True})
                call.assert_called_once_with(None)
                with patch.object(server.WATCHDOG, "reset_stream", return_value={"ok": True}) as reset:
                    with self.assertRaises(HTTPError) as blocked:
                        post({}, "http://example.invalid", "restart-stream")
                    self.assertEqual(blocked.exception.code, 403)
                    reset.assert_not_called()
                    self.assertEqual(post({}, route="restart-stream"), {"ok": True})
                    reset.assert_called_once_with(cam["name"])
                self.request.assert_not_called()
            finally:
                http.shutdown()
                thread.join(timeout=3)

    def test_dashboard_access_is_scoped_to_station_and_http_origin(self):
        station = "192.0.2.2"
        headers = {"Origin": "http://192.0.2.3:8088", "Host": "192.0.2.3:8088",
                   "Content-Type": "application/json"}
        for key, value in {
            "PAN3_CAMERAS": {"dayroom_cam"}, "PTZ_CONTROLLER": "192.0.2.1",
            "ONVIF_AUTH_REQUIRED": False, "HOST_IP": "192.0.2.3",
            "DASHBOARD_PORT": 8088, "PTZ_DASHBOARD_IP": station,
        }.items():
            self.enterContext(patch.object(server, key, value))
        self.assertTrue(server.dashboard_motor_access(SAMPLE_CAM, station, headers))
        self.assertFalse(server.motor_access(SAMPLE_CAM, station))
        self.assertFalse(server.dashboard_motor_access(SAMPLE_CAM, "192.0.2.4", headers))
        for key in headers:
            invalid = {**headers, key: "invalid"}
            self.assertFalse(server.dashboard_motor_access(SAMPLE_CAM, station, invalid))
        with patch.object(server, "PTZ_DASHBOARD_IP", ""):
            self.assertFalse(server.dashboard_motor_access(SAMPLE_CAM, station, headers))

    def test_dashboard_and_onvif_share_movement_lock_across_registry_copies(self):
        import threading
        lock = threading.Lock()
        with patch.dict(server.PTZ_LOCKS, {SAMPLE_CAM["name"]: lock}), lock:
            with self.assertRaisesRegex(server.PTZError, "busy"):
                server.send_wyze_ptz(dict(SAMPLE_CAM), 1, 0)
        self.request.assert_not_called()

    def test_direct_pan3_rejects_public_host(self):
        import pan3
        with patch.object(pan3, "STATE") as state, patch.object(
            pan3.urllib.request, "urlopen"
        ) as request:
            state.read_bytes.return_value = b'{"auth":{"access_token":"test","phone_id":"test"}}'
            request.return_value.__enter__.return_value.read.return_value = (
                b'{"data":{"device_list":[{"mac":"123","product_model":"HL_PAN3",'
                b'"device_params":{"ip":"8.8.8.8","dtls":1,"p2p_id":"test"},"enr":"test"}]}}'
            )
            with self.assertRaises(pan3.MotorError):
                pan3.camera_url("123")

    def test_preset_recall_uses_motor_coordinates(self):
        with patch.object(server.PTZ_CTRL, "get_presets", return_value=[
            {"token": "1", "pan": -1, "tilt": 0}
        ]):
            self.request.return_value = OK
            server.goto_preset(SAMPLE_CAM, "1")
            self.request.assert_called_once_with("/dayroom_cam/ptz", {
                "action": "goto", "horizontal": 359, "vertical": 90,
            })
            with self.assertRaises(server.PTZError):
                server.goto_preset(SAMPLE_CAM, "2")

    def test_absolute_move_uses_camera_transport(self):
        self.request.return_value = OK
        root = ET.fromstring(
            f'<AbsoluteMove xmlns:tt="{server.TT_NS}"><Position>'
            '<tt:PanTilt x="1" y="1"/></Position></AbsoluteMove>'
        )
        reply = server.build_soap_response(SAMPLE_CAM, "AbsoluteMove", root)
        self.assertIn("AbsoluteMoveResponse", reply)
        self.request.assert_called_once_with("/dayroom_cam/ptz", {
            "action": "goto", "horizontal": 0, "vertical": 0,
        })

    def test_zoom_only_request_does_not_command_the_motor(self):
        root = ET.fromstring(
            f'<ContinuousMove xmlns:tt="{server.TT_NS}"><Velocity>'
            '<tt:PanTilt x="0" y="0"/><tt:Zoom x="0.75"/></Velocity></ContinuousMove>'
        )
        reply = server.build_soap_response(SAMPLE_CAM, "ContinuousMove", root)
        self.assertIn("Optical zoom unavailable", reply)
        self.request.assert_not_called()
