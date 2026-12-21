# Adding a remote camera without changing the primary camera

The address belongs to a virtual camera on the bridge LAN. The Wyze camera can
remain remote. The Linux host requests one DHCP lease per additional camera.
Only that virtual endpoint uses the new MAC and address. No reservations,
default route changes, DNS updates, public forwarding or remote site edits.

## Prepare the host

1. Verify the bridge container uses host networking on Linux, with a /24 LAN,
   an existing primary camera and a Protect console on that LAN. Confirm the
   authorized DHCP server from network configuration. Check that the host and
   switch permit a second MAC, that no network manager will configure
   wyzecam* interfaces, and that no overlapping service, address or routing
   table exists. Verify the exact camera name, MAC and stable port from the
   registry. Never reuse another camera's port. Keep the primary camera,
   registry, engine, AI and PTZ settings intact. Back up private config and
   capture baseline recording, AI events, PTZ position and controller inventory.
2. Use authorized host administrator access. Require iproute2, Python 3,
   nftables, BusyBox udhcpc with ARP checking, systemd and macvlan support.
   Keep bridge containers unprivileged. Install camera_lease.py as root-owned
   /usr/local/libexec/wyze-camera mode 0755 and wyze-camera@.service in
   /etc/systemd/system mode 0644. Use /etc/wyze-camera mode 0700. Verify any
   existing files before changing them. Create a private root-only JSON file
   named after the camera's existing ONVIF port. Example for 8006.json only:

       {"parent":"ens18","primary":"192.0.2.9","controller":"192.0.2.1","dhcp":"192.0.2.1","rtsp":8555}

3. Run systemd-analyze verify on the unit, daemon-reload, then start only
   wyze-camera@8006.service. Require a successful lease within 45 seconds,
   an address matching /var/lib/wyze-camera/8006 on wyzecam8006, and a unique
   MAC in the DHCP lease table. Confirm the host's primary connectivity,
   default routes and DNS are unchanged. Check both dedicated nft tables,
   source rule and route to the controller. The virtual interface permits only
   DHCP and the controller's camera port, discovery and TCP RTSP. Require
   isolation of dashboard, host management and other camera ports. Do not
   enable persistence until these checks pass. Stop the unit on failure.
   Never guess an IP, use a forced assignment or relax host firewall rules.
4. Enable that unit and add PROTECT_CAMERA_IPS to the private runtime env and
   the new container. Use the original Wyze MAC and actual local DHCP result.
   Example only, PROTECT_CAMERA_IPS=AA11BB22CC44=192.0.2.81. Multiple pairs
   use commas. Keep HOST_IP, PROTECT_DISCOVERY_CAMERA, PTZ_CONTROLLER_IP
   unchanged. Set PROTECT_ADOPTIONS_FILE=/config/protect-adoptions.json.
   Preserve other settings. Follow the existing selfcontained lane for
   build, smoke test, replacement and rollback. The service requests the
   same lease after reboot. A changed address is rejected. If unavailable,
   investigate DHCP and controller mapping before changing saved state.
   The dashboard reports a missing lease and the primary continues serving.

## Adoption and acceptance

1. From the controller, check each advertised IP, packet source, port, serial,
   GetServices, stream and snapshot URLs. Verify the original primary still
   has PTZ, while the added camera matches its own capabilities. No aliases
   for any other cameras. Check the new feed before adoption. If missing
   from discovery, use Advanced Adoption with only the new address and port.
   Never submit the primary address for the second camera.
2. Use authorized Protect access to adopt only the requested camera using
   the existing private ONVIF credentials. Do not print credentials or store
   controller tokens on the bridge. Never forget, re-adopt, change an AI
   pairing or replace an existing camera. Stop on any identity conflict.
3. Verify the new camera is independently online in the correct recorder.
   Confirm distinct live video, advancing recording and playback on both
   cameras over at least two minutes. Compare primary camera ID and AI Port
   pairing, verify fresh frames and AI processing. Test bounded PTZ taps
   in all four directions and Stop after idle, restoring the original
   position without writing a preset. Check recording throughout.
4. After verification only, atomically update the private adoption file
   using the actual controller address, bridge registry MACs (uppercase
   colon format), endpoints and check date. Preserve unrelated records.
   Example shape:

       {"controller":"192.0.2.1","cameras":{"AA:11:BB:22:CC:44":{"endpoint":"192.0.2.81:8006","verified":"2026-01-01"}}}

   Confirm the dashboard reports the verified dates. This is a dated
   operator check. It does not poll Protect. Remove the receipt on unpairing.
5. On regression restore the previous container and private config, disable
   and stop only the new service, and verify removal of its interface, rule,
   route and two nft tables. Preserve rollback evidence and the lease pin.
   Confirm original video, AI and PTZ. Do not delete any Protect recordings.

For automatic DHCP provisioning on dashboard toggles, see [automatic discovery](automatic-discovery.md).
