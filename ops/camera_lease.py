#!/usr/bin/python3
"""One Linux macvlan DHCP lease per virtual camera. Run only from the host unit."""

import hashlib
import ipaddress
import json
import os
import re
import subprocess
import sys
from pathlib import Path

IP = "/usr/sbin/ip"
NFT = "/usr/sbin/nft"
BUSY = "/usr/bin/busybox"


def run(*cmd, data=None):
    return subprocess.run(
        cmd, input=data, capture_output=True, check=True, text=True
    ).stdout


def read_config(port):
    if not re.fullmatch(r"[1-9][0-9]{3,4}", port) or not 1024 <= int(port) <= 65535:
        raise ValueError("Invalid camera port")
    cfg = json.loads(Path(f"/etc/wyze-camera/{port}.json").read_text())
    if not re.fullmatch("[a-zA-Z0-9_-]{1,15}", cfg["parent"]):
        raise ValueError("Invalid parent")
    for key in ("primary", "controller", "dhcp"):
        cfg[key] = str(ipaddress.IPv4Address(cfg[key]))
    if cfg["primary"] == cfg["controller"] or cfg["rtsp"] == int(port):
        raise ValueError("Overlapping endpoints")
    if type(cfg["rtsp"]) is not int or not 1024 <= cfg["rtsp"] <= 65535:
        raise ValueError("Invalid RTSP port")
    return cfg


def validate(cfg, env, previous):
    addr = ipaddress.IPv4Address(env["ip"])
    lan = ipaddress.IPv4Network(cfg["primary"] + "/24", strict=False)
    lease = int(env["lease"])
    if (
        env["serverid"] != cfg["dhcp"]
        or env["subnet"] != "255.255.255.0"
        or addr not in lan
        or addr in (lan.network_address, lan.broadcast_address)
        or str(addr) in (cfg["controller"], cfg["primary"], cfg["dhcp"])
        or not 60 <= lease <= 4294967294
        or (previous and str(addr) != previous)
    ):
        raise ValueError("Unexpected DHCP offer or changed camera lease")
    return str(addr), lease


def firewall(dev, cfg, port):
    # Drop traffic to the alias before Docker DNAT, and prevent ARP flux.
    return f"""table inet {dev} {{
 set leases {{ type ipv4_addr; }}
 chain guard {{
  type filter hook prerouting priority -310; policy accept;
  iifname "{dev}" ip saddr {cfg["dhcp"]} udp sport 67 udp dport 68 accept
  iifname "{dev}" ip daddr @leases ip saddr {cfg["controller"]} tcp dport {{ {port}, {cfg["rtsp"]} }} accept
  iifname "{dev}" ip daddr @leases ip saddr {cfg["controller"]} udp dport 3702 accept
  iifname "{dev}" drop
  ip daddr @leases drop
 }}
}}
table arp {dev} {{
 set leases {{ type ipv4_addr; }}
 chain replies {{
  type filter hook output priority 0; policy accept;
  oifname != "{dev}" arp saddr ip @leases drop
 }}
}}
"""


def main():
    event = sys.argv[1]
    port = os.environ["CAMERA_PORT"]
    cfg = read_config(port)
    dev = "wyzecam" + port
    table = str(200000 + int(port))
    pref = "98"
    state = Path("/var/lib/wyze-camera") / port
    previous = (
        str(ipaddress.IPv4Address(state.read_text().strip())) if state.exists() else ""
    )
    parent = cfg["parent"]
    route = [cfg["controller"] + "/32", "dev", dev, "table", table]
    if event == "start":
        links = json.loads(run(IP, "-j", "-4", "addr", "show", "dev", parent))
        if not any(
            a["local"] == cfg["primary"] and a["prefixlen"] == 24
            for a in links[0]["addr_info"]
        ):
            raise ValueError("Wrong host network")
        if Path("/sys/class/net", dev).exists():
            raise ValueError("Interface already exists")
        for family in ("inet", "arp"):
            if f"table {family} {dev}" in run(NFT, "list", "tables").splitlines():
                raise ValueError("Firewall table already exists")
        if any(str(r.get("table")) == table for r in json.loads(run(IP, "-j", "rule"))):
            raise ValueError("Policy table already in use")
        if any(
            str(r.get("table")) == table
            for r in json.loads(run(IP, "-j", "route", "show", "table", "all"))
        ):
            raise ValueError("Routing table already in use")
        mac = "02:" + hashlib.sha256((cfg["primary"] + ":" + port).encode()).digest()[
            :5
        ].hex(":")
        run(NFT, "-f", "-", data=firewall(dev, cfg, port))
        try:
            run(
                IP,
                "link",
                "add",
                "link",
                parent,
                "name",
                dev,
                "address",
                mac,
                "type",
                "macvlan",
                "mode",
                "bridge",
            )
        except subprocess.CalledProcessError:
            run(
                NFT,
                "-f",
                "-",
                data=f"delete table inet {dev}\ndelete table arp {dev}\n",
            )
            raise
        Path("/run/wyze-camera", port).write_text(dev)
        Path(f"/proc/sys/net/ipv4/conf/{dev}/arp_ignore").write_text("1")
        Path(f"/proc/sys/net/ipv6/conf/{dev}/disable_ipv6").write_text("1")
        run(IP, "link", "set", dev, "up")
        run(IP, "route", "add", *route)
        args = [
            BUSY,
            "udhcpc",
            "-f",
            "-B",
            "-a",
            "-i",
            dev,
            "-s",
            str(Path(__file__).resolve()),
        ]
        if previous:
            args.extend(["-r", str(ipaddress.IPv4Address(previous))])
        os.execv(BUSY, args)
    if event == "stop":
        marker = Path("/run/wyze-camera", port)
        if not marker.exists():
            return
        if previous:
            drop_rule(previous, pref, table)
        if Path("/sys/class/net", dev).exists():
            run(IP, "link", "del", dev)
        run(NFT, "-f", "-", data=f"delete table inet {dev}\ndelete table arp {dev}\n")
        marker.unlink()
        return
    if os.environ["interface"] != dev:
        raise ValueError("Wrong DHCP interface")
    if event in ("deconfig", "nak"):
        run(IP, "-4", "addr", "flush", "dev", dev)
        return
    if event not in ("bound", "renew"):
        return
    addr, duration = validate(cfg, os.environ, previous)
    if not previous:
        state.write_text(addr)
    # Atomic set replacement on renewal. Never change host DNS, gateway or LAN routes.
    run(
        NFT,
        "-f",
        "-",
        data="".join(
            f"flush set {family} {dev} leases\nadd element {family} {dev} leases {{ {addr} }}\n"
            for family in ("inet", "arp")
        ),
    )
    if not has_rule(addr, pref, table):
        run(IP, "rule", "add", "priority", pref, "from", addr, "lookup", table)
    run(
        IP,
        "addr",
        "replace",
        addr + "/32",
        "dev",
        dev,
        "noprefixroute",
        "valid_lft",
        str(duration),
        "preferred_lft",
        str(duration),
    )


def has_rule(addr, pref, table):
    return any(
        str(r.get("priority")) == pref
        and str(r.get("table")) == table
        and r.get("src") == addr
        for r in json.loads(run(IP, "-j", "rule"))
    )


def drop_rule(addr, pref, table):
    if has_rule(addr, pref, table):
        run(IP, "rule", "del", "priority", pref, "from", addr, "lookup", table)


if __name__ == "__main__":
    main()
