# ONVIF toggle to Protect discovery

Use this procedure only for a Linux host already running the multi-IP bridge
with one established primary camera and one dedicated DHCP camera. The host
owns network privileges. The bridge has no systemd control or Docker socket.

## Prepare once

1. Verify the existing bridge, host, approved workstation, controller, camera
   registry, DHCP and healthy dedicated unit against the live dashboard.
   Confirm the existing [multi-IP prerequisites](multi-ip.md). Record both
   existing endpoints, recording timestamps, PTZ position, and AI counters.
   Back up the private settings and registry. Verify the registry is a
   regular file within a mounted config directory and that the bridge can
   write that directory. Compare all registry MACs and ports to the live
   fleet. Require unique identities. Exclude every existing independent
   address. The example uses primary port 8002 and dedicated port 8006.
   Check that only 8004 needs immediate provisioning and is already enabled.
   Never infer a request for other cameras from their old enabled state.
2. Stage reviewed ops files in a private root-owned directory. Do not run
   privileged code from shared writable checkouts. Check the existing
   /usr/local/libexec/wyze-camera and wyze-camera@.service against this
   revision. Leave them and the working service untouched. Confirm no
   overlap with existing managed units or files. From the staging directory
   containing ops, run the following as host administrator, substituting
   the actual absolute registry file path.

       python3 -B -m ops.prepare_auto --registry "$REGISTRY" --primary 8002 --template 8006 --bootstrap 8004

   This first-install generator creates private per-port templates from the
   working unit and /etc/wyze-camera/auto/policy.json. It starts no units.
   Verify the protected list and initial actions before proceeding. The
   policy covers the current fleet. For new hardware, verify identity and
   stable port before appending a matching entry and tagged template.
3. Install ops/auto_discovery.py as root-owned /usr/local/libexec/wyze-auto-discovery
   mode 0755. Install the two wyze-auto-discovery units in /etc/systemd/system
   mode 0644. In wyze-auto-discovery.service.d/registry.conf add the following
   drop-in, replacing the example source with the actual absolute path.
   Mount only this file. Each service activation sees the latest atomic rename.

       [Service]
       BindReadOnlyPaths=/example/config/onvif-registry.json:/var/lib/wyze-auto/onvif-registry.json

   Run systemd-analyze verify, daemon-reload, then start wyze-auto-discovery.service
   once. Require only the requested new instance to start. Check the lease
   pin, MAC, firewall and route as in multi-ip.md. Stop on a conflict or a
   missing lease after 45 seconds. No forced addresses or DHCP reservations.
4. Follow the existing selfcontained build and rollback procedure. Keep the
   existing PROTECT_CAMERA_IPS, discovery pin, controller, workstation, AI,
   PTZ, host networking and all existing mounts. Add a read-only directory
   bind /etc/wyze-camera/auto:/run/wyze-auto:ro and persistent private
   PROTECT_AUTO_FILE=/run/wyze-auto/policy.json. Confirm the bridge process
   can read it. Do not add automatic addresses to PROTECT_CAMERA_IPS.
   Confirm the new endpoint is bound to the leased address on 8004. Enable
   and start wyze-auto-discovery.timer. Leave individual automatic instances
   disabled at boot. The timer recovers saved requests after reboot.

## Verify and recover

Check the status API, live dashboard, discovery source, ONVIF capabilities,
RTSP and the recorder's pending camera inventory. Verify original recording,
AI frames and bounded PTZ with Stop and position restore. Do not adopt, forget
or reset any camera. Discovery never authorizes pairing or recording.
A toggle from the trusted dashboard saves a boolean intent. The host checks
every five seconds and the bridge retries binding every three seconds.
Disabling removes the listener and stops only its automatic unit. A changed
lease is rejected. Check the unit journal and the pinned lease on timeout.

If a regression occurs, stop and disable the new timer, wait for the
oneshot to finish, stop only newly started automatic instances, and restore
the prior bridge and private settings. Preserve registry evidence, the
established DHCP service, the two original camera endpoints and AI pairing.
