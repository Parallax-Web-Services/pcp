#!/usr/bin/env python3
"""Move one cPanel site using the workstation's SSH access to its source and PCP destination."""

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "host"))
from cpanel import make_package, source_options, ssh_command
from panel import package
from siteconfig import check_domain


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", help="SSH account or alias on the installed PCP destination")
    parser.add_argument("domain", help="Fresh destination hostname")
    source_options(parser)
    args = parser.parse_args()
    check_domain(args.domain)
    os.umask(0o077)
    ssh = ssh_command(args.destination, args.ssh_config)
    with tempfile.TemporaryDirectory(prefix="pcp-relay-") as directory:
        folder = Path(directory) / "package"
        folder.mkdir(mode=0o700)
        make_package(args, folder)
        receive = shlex.join(["sudo", "-n", "/usr/local/sbin/parallax-cp", "import-cpanel", args.domain, "--stdin-package"])
        with subprocess.Popen([*ssh, receive], stdin=subprocess.PIPE) as child:
            try:
                with tarfile.open(fileobj=child.stdin, mode="w|") as tar:
                    for name in ("manifest.json", *package.FILES):
                        tar.add(folder / name, arcname=name, recursive=False)
            finally:
                child.stdin.close()
            if child.wait():
                raise ValueError("The destination did not confirm the transfer. Check its diagnostics.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, EOFError, tarfile.TarError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
