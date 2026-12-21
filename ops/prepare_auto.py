"""One-time host setup. Derive a private, bounded policy from verified bridge inventory."""

import argparse
import json
import os
from pathlib import Path

from ops.auto_discovery import actions, read_registry


def plan(registry, template, protected, bootstrap):
    ports = {
        key.replace(":", ""): row["port"]
        for key, row in registry.items()
        if row["port"] not in protected
    }
    all_ports = [row["port"] for row in registry.values()]
    if (
        len(set(all_ports)) != len(all_ports)
        or not set(protected).issubset(all_ports)
        or len(ports) + len(set(protected)) != len(registry)
        or not set(bootstrap).issubset(ports.values())
        or any("auto_lease" in row for row in registry.values())
    ):
        raise ValueError("Review registry before initial provisioning")
    policy = {k: template[k] for k in ("primary", "controller", "rtsp")}
    policy.update(ports=ports, protected=protected, bootstrap=bootstrap)
    if sorted(actions(policy, registry)) != sorted(
        ("start", port) for port in bootstrap
    ):
        raise ValueError("Unexpected initial requests")
    return policy


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--registry", required=True)
    parser.add_argument("--primary", type=int, required=True)
    parser.add_argument("--template", type=int, required=True)
    parser.add_argument("--bootstrap", type=int, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    root = Path("/etc/wyze-camera")
    template = json.loads((root / f"{args.template}.json").read_text())
    if set(template) != {"parent", "primary", "controller", "dhcp", "rtsp"}:
        raise ValueError("Unexpected lease template")
    policy = plan(
        read_registry(args.registry),
        template,
        [args.primary, args.template],
        [args.bootstrap],
    )
    configs = {
        root / f"{port}.json": dict(template, auto_mac=mac)
        for mac, port in policy["ports"].items()
    }
    configs[root / "auto/policy.json"] = policy
    for path, data in configs.items():
        if path.exists() and json.loads(path.read_text()) != data:
            raise ValueError("Conflicting managed unit or existing policy")
    (root / "auto").mkdir(exist_ok=True)
    for path, data in configs.items():
        if not path.exists():
            with path.open("x") as f:
                json.dump(data, f)


if __name__ == "__main__":
    main()
