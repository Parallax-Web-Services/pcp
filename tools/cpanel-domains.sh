#!/bin/sh
# Read primary domains only. Works on cPanel hosts without a working WHM API.
set -eu
dir=${1:-/var/cpanel/users}
test -d "$dir" && test -r "$dir" || { echo "Cannot read cPanel account directory." >&2; exit 1; }
for record in "$dir"/*; do
    [ -f "$record" ] && [ ! -L "$record" ] || continue
    awk '/^DNS=/ {sub(/^DNS=/, ""); sub(/\r$/, ""); if (length($0)) print; exit}' "$record"
done
