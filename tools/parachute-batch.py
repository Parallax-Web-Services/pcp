#!/usr/bin/env python3
"""Execute the saved site choices from a hosted PCP cPanel review."""
import argparse
import json
import os
from pathlib import Path, PurePosixPath
import shlex
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/"host")]
from cpanel import ssh_command
from panel.parachute import MAX_BYTES, normalize
from sitearchive import archive_site


def exclusions(row, all_sites, base):
    root = PurePosixPath(base)
    excluded = set()
    for other in all_sites:
        if other["domain"] == row["domain"] or other["sourceAccount"] != row["sourceAccount"]:
            continue
        if not other["filesRoot"] or not other["documentRoot"]:
            raise ValueError("Verify the directory of " + other["domain"] + " before capturing another site from this account.")
        for value in (other["filesRoot"], other["documentRoot"]):
            path = PurePosixPath(value)
            if path == root:
                raise ValueError("These sites share a directory and cannot be captured independently: " + row["domain"] + ", " + other["domain"])
            if path.is_relative_to(root):
                excluded.add(str(path.relative_to(root)))
    return sorted(excluded)


def execute(row, sites, args, source):
    domain, action = row["domain"], row["decision"]["action"]
    if action == "archive":
        omit = exclusions(row,sites,row["filesRoot"])
        with tempfile.TemporaryDirectory(prefix="parachute-site-archive-") as stage:
            bundle = Path(stage)/"site.tar.gz"
            sha = archive_site(row,source,args.ssh_config,omit,bundle)
            receiver = shlex.join(["sudo","-n","/usr/local/sbin/parallax-cp","store-site-archive",domain,sha])
            with bundle.open("rb") as src:
                subprocess.run([*ssh_command(args.destination,args.ssh_config),receiver],stdin=src,check=True)
        return
    if row["filesRoot"] != row["documentRoot"]:
        raise ValueError(domain + " uses an application directory outside the document root. The website transfer needs application-specific runtime settings. Archive supports the complete directory.")
    command = [sys.executable,str(ROOT/"tools/parachute-transfer.py"),args.destination,domain,"--ssh",source,
               "--source-account",row["sourceAccount"],"--source-domain",domain,"--document-root",row["documentRoot"]]
    if args.ssh_config:
        command += ["--ssh-config",str(args.ssh_config)]
    if args.public_https:
        command.append("--public-https")
    mode = row["decision"]["databaseMode"]
    if mode == "selected":
        command += ["--database",row["decision"]["databases"][0]]
    if mode == "none" or (mode == "auto" and row["accountDatabases"] == []):
        command.append("--files-only")
    for path in exclusions(row,sites,row["documentRoot"]):
        command += ["--exclude-root",path]
    subprocess.run(command,check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest",type=Path,help="Download the reviewed manifest from PCP")
    parser.add_argument("--site",action="append",default=[],help="Limit the run to this exact reviewed hostname")
    parser.add_argument("--ssh",help="Existing SSH alias for the source cPanel administrator")
    parser.add_argument("--destination",help="SSH alias for the PCP host which stores archives or serves migrations")
    parser.add_argument("--ssh-config",type=Path)
    parser.add_argument("--public-https",action="store_true",help="Select the public HTTPS origin for sites marked Migrate")
    parser.add_argument("--execute",action="store_true",help="Capture marked sites; otherwise show the choices")
    args = parser.parse_args()
    os.umask(0o077)
    with args.manifest.open("rb") as inp:
        doc,_ = normalize(inp.read(MAX_BYTES+1),"parachute")
    if "sourceServer" not in doc:
        raise ValueError("A cPanel inventory with saved site decisions is required.")
    selected = [r for r in doc["sites"] if not args.site or r["domain"] in args.site]
    if set(args.site) - {r["domain"] for r in selected}:
        raise ValueError("A requested site is not in this review.")
    actionable = []
    for row in selected:
        action = row["decision"]["action"]
        print(f"{action:8} {row['domain']}",flush=True)
        if action in ("archive","migrate"):
            actionable.append(row)
    if not args.execute or not actionable:
        return
    if not args.destination:
        raise ValueError("Supply --destination for the reviewed archive or migration.")
    source = args.ssh or doc["sourceServer"]
    collector = ROOT/"tools/cpanel-inventory.pl"
    live = subprocess.run([*ssh_command(source,args.ssh_config),shlex.join(
        ["/usr/local/cpanel/3rdparty/bin/perl","-",doc["sourceServer"]])],
        input=collector.read_bytes(),stdout=subprocess.PIPE,check=True)
    fresh,_ = normalize(live.stdout,"parachute")
    current = {r["domain"]:r for r in fresh["sites"]}
    for row in actionable:
        actual = current.get(row["domain"])
        if (not actual or not row["documentRoot"] or not row["filesRoot"] or
                any(row[key] != actual[key] for key in ("sourceAccount","documentRoot","filesRoot","accountDatabases","sourceAddresses","aliases"))):
            raise ValueError("Refresh the source inventory before acting on " + row["domain"])
        exclusions(row,fresh["sites"],row["filesRoot"])
    for row in actionable:
        execute(row,fresh["sites"],args,source)


if __name__ == "__main__":
    try:
        main()
    except (ValueError,OSError,EOFError,subprocess.CalledProcessError) as error:
        sys.exit(str(error))
