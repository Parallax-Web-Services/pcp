#!/usr/bin/env python3
"""Pair an administrative cPanel source with a PCP host using a dedicated read-only SSH key."""
import argparse
import base64
import ipaddress
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "host")]
from cpanel import ssh_command
from siteconfig import check_domain


def remote(alias, config, command, data=None):
    return subprocess.check_output([*ssh_command(alias, config), command], input=data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", help="Source hostname used in the cPanel inventory")
    parser.add_argument("--source", required=True, help="Administrative SSH alias on this workstation")
    parser.add_argument("--destination", required=True, help="SSH alias of the installed PCP destination")
    parser.add_argument("--ssh-config", type=Path)
    parser.add_argument("--connect-host", help="SSH address reachable from the destination, defaults to the source hostname")
    parser.add_argument("--port", type=int, default=22)
    parser.add_argument("--site", action="append", default=[], help="Authorize only this website, repeat for more sites")
    args = parser.parse_args()
    server = check_domain(args.server)
    sites = sorted({check_domain(site) for site in args.site})
    address = args.connect_host or server
    try:
        address = str(ipaddress.ip_address(address))
    except ValueError:
        address = check_domain(address)
    if not 1 <= args.port <= 65535:
        parser.error("Invalid SSH port")
    origin = lambda cmd, data=None: remote(args.source, args.ssh_config, cmd, data)
    dest = lambda cmd, data=None: remote(args.destination, args.ssh_config, cmd, data)
    public = origin("sudo -n cat /etc/ssh/ssh_host_ed25519_key.pub").decode().split()
    if len(public) < 2 or public[0] != "ssh-ed25519":
        raise ValueError("The source needs a verified Ed25519 SSH host key.")
    base64.b64decode(public[1], validate=True)
    folder = "/etc/parallax-cp/transfer-connections/" + server
    key = dest("sudo -n sh -s -- " + shlex.quote(folder), b"""set -eu
umask 077
test -e /etc/parallax-cp/installation
install -d -o root -g root -m 0755 "$1"
if ! test -e "$1/key"; then ssh-keygen -q -t ed25519 -N '' -C pcp-read-only -f "$1/key"; fi
ssh-keygen -y -f "$1/key"
""").decode().strip().split()
    if len(key) < 2 or key[0] != "ssh-ed25519":
        raise ValueError("Invalid destination-generated public key")
    base64.b64decode(key[1], validate=True)
    forced = "/usr/local/cpanel/3rdparty/bin/perl /usr/local/libexec/parallax-cp-source/reader.pl " + " ".join([server, *sites])
    marker = "pcp-source-" + server
    line = f'restrict,command="{forced}" {key[0]} {key[1]} {marker}'
    install = """set -eu
umask 077
dir=/usr/local/libexec/parallax-cp-source
install -d -o root -g root -m 0755 "$dir"
exec 9>"$dir/install.lock"
flock -x 9
"""
    for name, src in [("reader.pl", "cpanel-source-reader.pl"), ("cpanel-inventory.pl", "cpanel-inventory.pl")]:
        contents = base64.b64encode((ROOT / "tools" / src).read_bytes()).decode()
        install += f"tmp=$(mktemp \"$dir/.reader.XXXXXXXX\")\nprintf '%s' {contents} | base64 -d > \"$tmp\"\n/usr/local/cpanel/3rdparty/bin/perl -c \"$tmp\"\nchmod 0644 \"$tmp\"\nmv -T \"$tmp\" \"$dir/{name}\"\n"
    install += """root_home=$(getent passwd root | cut -d: -f6)
install -d -m 0700 "$root_home/.ssh"
file="$root_home/.ssh/authorized_keys"
test ! -L "$file"
tmp=$(mktemp "$root_home/.ssh/.pcp-keys.XXXXXXXX")
trap 'rm -f -- "$tmp"' EXIT
if test -f "$file"; then awk -v key="$2" -v tag="$3" '!(index($0,key) && $NF==tag)' "$file" > "$tmp"; fi
printf '%s\\n' "$1" >> "$tmp"
chmod 0600 "$tmp"
mv -T "$tmp" "$file"
if command -v restorecon >/dev/null; then restorecon "$file"; fi
"""
    origin(shlex.join(["sudo","-n","bash","-s","--",line,key[1],marker]), install.encode())
    profile = json.dumps({"server":server, "sites":sites})
    config = (f"Host source\n HostName {address}\n Port {args.port}\n User root\n IdentityFile {folder}/key\n"
              f" IdentitiesOnly yes\n IdentityAgent none\n HostKeyAlias pcp-origin\n UserKnownHostsFile {folder}/known_hosts\n"
              " GlobalKnownHostsFile /dev/null\n ConnectTimeout 10\n ServerAliveInterval 30\n ServerAliveCountMax 3\n")
    command = """set -eu
umask 077
cd "$1"
printf '%s\\n' "$2" > known_hosts.new
mv -T known_hosts.new known_hosts
printf '%s' "$3" > ssh.conf.new
ssh -nT -F ssh.conf.new -o BatchMode=yes -o StrictHostKeyChecking=yes source pcp-inventory > inventory.tmp
python3 -c 'import json,sys;d=json.load(open("inventory.tmp"));assert d["sourceServer"]==sys.argv[1] and d["sites"]' "$4"
rm -f inventory.tmp
mv -T ssh.conf.new ssh.conf
printf '%s\\n' "$5" > public.json.new
chmod 0644 public.json.new
mv -T public.json.new public.json
"""
    dest(shlex.join(["sudo","-n","bash","-s","--",folder,"pcp-origin "+" ".join(public[:2]),config,server,profile]), command.encode())
    if json.loads(dest(shlex.join(["cat",folder+"/public.json"]))) != json.loads(profile):
        raise ValueError("The destination has not recorded the verified connection.")
    print("Verified read-only cPanel connection for", server)


if __name__ == "__main__":
    main()
