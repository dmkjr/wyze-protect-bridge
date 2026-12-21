#!/usr/bin/python3
"""Reconcile only authorized camera interfaces from persisted ONVIF toggles."""

import json
import os
import re
import stat
import subprocess
from pathlib import Path

POLICY = Path("/etc/wyze-camera/auto/policy.json")


def actions(policy, registry):
    # Registry values never supply network settings or a unit name.
    result = []
    ports = policy["ports"]
    for mac, port in ports.items():
        if (
            not re.fullmatch("[0-9A-F]{12}|[A-Z0-9]{2}_[A-Z0-9]{3}_[A-Z0-9]{12}", mac)
            or type(port) is not int
            or not 8001 <= port <= 8099
            or port in policy["protected"]
            or list(ports.values()).count(port) != 1
        ):
            raise ValueError("Invalid managed camera")
        rows = [
            (key.replace(":", ""), rec)
            for key, rec in registry.items()
            if rec["port"] == port or key.replace(":", "") == mac
        ]
        if len(rows) != 1:
            continue
        identity, row = rows[0]
        if identity != mac or row["port"] != port:
            continue
        if row.get("auto_lease") is not True and port not in policy["bootstrap"]:
            continue
        if row.get("enabled") is False:
            result.append(("stop", port))
        elif row.get("enabled") is True:
            result.append(("start", port))
    return result


def read_registry(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 262144:
            raise ValueError("Invalid registry")
        return json.loads(f.read(262145))


def main():
    policy = json.loads(POLICY.read_text())
    registry = read_registry("/var/lib/wyze-auto/onvif-registry.json")
    for action, port in actions(policy, registry):
        unit = f"wyze-camera@{port}.service"
        cfg = json.loads(Path(f"/etc/wyze-camera/{port}.json").read_text())
        if policy["ports"].get(cfg.get("auto_mac")) != port:
            raise ValueError("Not a managed camera unit")
        if any(cfg[k] != policy[k] for k in ("primary", "controller", "rtsp")):
            raise ValueError("Wrong camera network")
        cmd = ["/usr/bin/systemctl"]
        state = subprocess.check_output(
            cmd + ["show", "-p", "ActiveState", "--value", unit], text=True, timeout=3
        ).strip()
        if (action == "start" and state == "inactive") or (
            action == "stop" and state == "active"
        ):
            subprocess.run(cmd + ["--no-block", action, unit], check=True, timeout=5)


if __name__ == "__main__":
    main()
