#!/usr/bin/env bash
# Install a dedicated, loopback Aperture gateway and its local operations service.
set -euo pipefail
umask 022

fail() { printf '%s\n' "$1" >&2; exit 1; }

[[ $# == 3 || ($# == 5 && $4 == --stage) ]] ||
    fail 'Usage: bash ops/native/install.sh APERTURE_BINARY POOL_JSON SITES_JSON [--stage DIRECTORY]'

here=$(cd "$(dirname "$0")" && pwd -P)
source_root=$(cd "$here/../.." && pwd -P)
aperture=$(realpath -e -- "$1")
pool=$(realpath -e -- "$2")
sites=$(realpath -e -- "$3")
[[ -f "$aperture" && -x "$aperture" ]] || fail 'Supply an executable Aperture binary.'
/usr/bin/python3 "$source_root/host/native.py" validate "$sites" "$pool"

stage=
if [[ $# == 5 ]]; then
    stage=$(realpath -e -- "$5")
    [[ -d "$stage" && "$stage" != / ]] || fail 'Choose a staging directory outside the system root.'
else
    [[ $(id -u) == 0 ]] || fail 'Run as root on the dedicated Ubuntu host.'
    . /etc/os-release
    [[ "$ID:$VERSION_ID" == ubuntu:24.04 && -d /run/systemd/system ]] ||
        fail 'Ubuntu 24.04 with systemd is required.'
    exec 9>/run/lock/pcp-native-install.lock
    flock -x 9
fi

base="$stage/opt/pcp-native"
config="$stage/etc/pcp-native"
state="$stage/var/lib/pcp-native"
units="$stage/etc/systemd/system"
marker="$base/installation"
panel_marker="$base/panel-identity"
managed=(pcp-native-gateway.service pcp-native-ops.socket pcp-native-ops@.service
    pcp-native-panel.socket pcp-native-panel@.service)

if [[ -e "$marker" || -L "$marker" ]]; then
    [[ -f "$marker" && ! -L "$marker" && $(cat "$marker") == pcp-native-v1 ]] ||
        fail 'Unrecognized PCP installation marker.'
else
    for path in "$base" "$config" "$state" "${managed[@]/#/$units/}"; do
        [[ ! -e "$path" && ! -L "$path" ]] || fail "An existing resource occupies $path."
    done
    if [[ -z "$stage" ]] && { getent passwd pcp-edge >/dev/null || getent group pcp-edge >/dev/null; }; then
        fail 'The pcp-edge identity already exists.'
    fi
fi

for path in "$base" "$base/bin" "$config" "$state" "$state/vhosts" "$state/operations"; do
    [[ ! -L "$path" && (! -e "$path" || -d "$path") ]] || fail "Unexpected object at $path."
done
if [[ -e "$panel_marker" || -L "$panel_marker" ]]; then
    [[ -f "$panel_marker" && ! -L "$panel_marker" && $(cat "$panel_marker") == pcp-native-panel-v1 ]] ||
        fail 'Unrecognized PCP dashboard identity marker.'
elif [[ -z "$stage" ]]; then
    if getent passwd pcp-panel >/dev/null || getent group pcp-panel >/dev/null; then
        fail 'The pcp-panel identity already exists.'
    fi
    for path in "$units/pcp-native-panel.socket" "$units/pcp-native-panel@.service"; do
        [[ ! -e "$path" && ! -L "$path" ]] || fail "An existing resource occupies $path."
    done
fi
for kind in pool sites; do
    destination="$config/$kind.json"
    [[ ! -L "$destination" && (! -e "$destination" || -f "$destination") ]] ||
        fail "Unexpected object at $destination."
    if [[ -e "$destination" ]] && ! cmp -s -- "${!kind}" "$destination"; then
        fail "Preserving the operator configuration at $destination. Supply that file when upgrading."
    fi
done

publish() {
    local input=$1 output=$2 mode=$3 temporary
    [[ ! -L "$output" && (! -e "$output" || -f "$output") ]] ||
        fail "Unexpected object at $output."
    if [[ -f "$output" ]] && cmp -s -- "$input" "$output"; then
        chmod "$mode" "$output"
        return
    fi
    temporary=$(mktemp "${output}.tmp.XXXXXXXX")
    install -m "$mode" -- "$input" "$temporary"
    mv -T -- "$temporary" "$output"
}

mkdir -p -- "$units"
install -d -m 0755 -- "$base" "$base/bin" "$config"
printf '%s\n' pcp-native-v1 > "$marker"
if [[ -z "$stage" ]]; then
    if ! getent passwd pcp-edge >/dev/null; then
        useradd --system --user-group --no-create-home --home-dir /var/lib/pcp-native \
            --shell /usr/sbin/nologin pcp-edge
    fi
    [[ $(id -u pcp-edge) != 0 && $(id -gn pcp-edge) == pcp-edge ]] ||
        fail 'Unexpected pcp-edge service identity.'
    if ! getent passwd pcp-panel >/dev/null; then
        useradd --system --user-group --no-create-home --home-dir /nonexistent \
            --shell /usr/sbin/nologin pcp-panel
    fi
    [[ $(id -u pcp-panel) != 0 && $(id -gn pcp-panel) == pcp-panel ]] ||
        fail 'Unexpected pcp-panel dashboard identity.'
    printf '%s\n' pcp-native-panel-v1 > "$panel_marker"
    install -d -m 0750 -o root -g pcp-edge -- "$state"
    install -d -m 0700 -o pcp-edge -g pcp-edge -- "$state/vhosts" "$state/operations"
else
    install -d -m 0700 -- "$state" "$state/vhosts" "$state/operations"
fi

publish "$aperture" "$base/bin/aperture" 0755
publish "$source_root/host/native.py" "$base/bin/pcp-native" 0755
publish "$pool" "$config/pool.json" 0644
publish "$sites" "$config/sites.json" 0644
for unit in "${managed[@]}"; do
    template=$unit
    if [[ "$unit" == pcp-native-panel@.service ]]; then
        template=pcp-native-ops@.service
    fi
    publish "$here/$template" "$units/$unit" 0644
done

if [[ -n "$stage" ]]; then
    printf 'Staged PCP native files under %s\n' "$stage"
else
    systemctl daemon-reload
    printf '%s\n' 'Installed PCP native files. Start the gateway and socket when the pool and workers are ready.'
fi
