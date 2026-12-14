# Wyze Protect Bridge — Home Assistant OS Add-on

Bridge your Wyze cameras (and any external `go2rtc` RTSP camera) into **UniFi Protect** and **Keystone AI** with native ONVIF WS-Discovery, PTZ control, AAC audio for Smart Audio detections, and ONVIF PullPoint motion/doorbell events.

## Why `RTSP_PORT=8555` and `DASHBOARD_PORT=8088`?
Home Assistant OS already runs its built-in `go2rtc` on `:8554` and often uses `:8080` for other add-ons. This add-on uses `host_network: true` (required for UDP multicast WS-Discovery on `239.255.255.250:3702`) and defaults to `RTSP_PORT=8555` + `DASHBOARD_PORT=8088` so there are zero port collisions.

## Quick Setup
1. Set `host_ip` to your Home Assistant host's LAN IP (e.g. `192.168.1.50`).
2. Start the add-on and click **Open Web UI** to view your cameras, toggle **Protect ON / OFF**, and copy ONVIF adoption endpoints.
3. In **UniFi Protect → Settings → System → Advanced**, enable **Discover Third-Party Cameras** and adopt your Wyze cameras.
4. Pair adopted cameras with your **Keystone virtual AI Port** for local Smart Detections, Smart Audio, Face/LPR, and Find Anything search.
