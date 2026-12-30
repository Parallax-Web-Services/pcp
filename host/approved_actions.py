"""Optional PCP socket service. Map one request to one host-authorized operation."""

import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


POLICY = Path("/etc/parallax-cp/approved-actions.json")
HOST = "/usr/local/sbin/parallax-cp"
BUNDLES = Path("/var/lib/parallax-cp-host/approved-bundles")
DNS_HOOK = "/etc/parallax-cp/set-dns-address"
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?")


def trusted(path, *, directory=False):
    for entry in (path, *path.parents):
        info = entry.lstat()
        expected = stat.S_ISDIR if directory or entry != path else stat.S_ISREG
        if info.st_uid or info.st_mode & 0o022 or not expected(info.st_mode):
            raise ValueError("Host policy is not protected")


def command(packet, policy):
    site = packet.get("domain")
    action = packet.get("action")
    if not isinstance(site, str) or len(site) > 253 or not DOMAIN.fullmatch(site):
        raise ValueError("Invalid site")
    rules = policy[site]
    fields = set(packet) - {"domain", "action"}
    if action == "backup" and not fields and rules.get("backup") is True:
        return [HOST, "backup", site]
    if action == "reload-service" and not fields:
        unit = rules.get("reload-service")
        if isinstance(unit, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._@-]{0,126}\.service", unit):
            return ["/usr/bin/systemctl", "reload", unit]
    if action == "deploy" and fields == {"release"} and rules.get("deploy") is True:
        sha = packet["release"]
        if isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", sha):
            bundle = BUNDLES / site / (sha + ".bundle")
            trusted(bundle)
            return [HOST, "deploy", site, str(bundle), sha]
    name = packet.get("hostname")
    if not isinstance(name, str) or len(name) > 253 or not DOMAIN.fullmatch(name):
        raise ValueError("Invalid hostname")
    if action == "renew-tls" and fields == {"hostname"}:
        if isinstance(rules.get(action), list) and name in rules[action]:
            return ["/usr/bin/certbot", "renew", "--non-interactive", "--cert-name", name]
    if action == "dns-address" and fields == {"hostname", "address"}:
        address = ipaddress.ip_address(packet["address"])
        if (isinstance(packet["address"], str) and address.is_global and not address.is_multicast
                and str(address) in rules["dns-address"][name] and isinstance(rules["dns-address"][name], list)):
            trusted(Path(DNS_HOOK))
            return [DNS_HOOK, name, "A" if address.version == 4 else "AAAA", str(address)]
    raise ValueError("Not authorized by the host")


def main():
    try:
        line = sys.stdin.buffer.readline(4097)
        if len(line) > 4096 or not line.endswith(b"\n"):
            raise ValueError
        trusted(POLICY)
        args = command(json.loads(line), json.loads(POLICY.read_text()))
        subprocess.run(args, cwd="/", env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "HOME": "/root"},
                       check=True, timeout=80, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print('{"ok":true}')
    except Exception:
        print('{"ok":false,"error":"Operation unconfirmed. Check host policy and state."}')


if __name__ == "__main__":
    main()
