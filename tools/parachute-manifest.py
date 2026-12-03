#!/usr/bin/env python3
"""Write a portable manifest from a local export or a pipe, without provider credentials."""

import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from panel.parachute import MAX_BYTES, normalize


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "kind", choices=("parachute", "whm", "cpanel-domains", "forge", "plesk")
    )
    parser.add_argument("input", help="Export filename or - for standard input")
    parser.add_argument(
        "--output", type=Path, required=True, help="New private JSON file"
    )
    args = parser.parse_args()
    if args.input == "-":
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
    else:
        with open(args.input, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
    doc, _ = normalize(raw, args.kind)
    with os.fdopen(
        os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
    ) as out:
        json.dump(doc, out, indent=2)
        out.write("\n")
    print(f"Wrote {len(doc['sites'])} sites to {args.output}.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
