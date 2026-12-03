#!/usr/bin/env bash
# Install the single-server private preview on Ubuntu 24.04.
set -euo pipefail
test "$(id -u)" = 0 || { echo "Run as root on the target guest." >&2; exit 1; }
. /etc/os-release
test "$ID:$VERSION_ID" = ubuntu:24.04 || { echo "This installer targets Ubuntu 24.04." >&2; exit 1; }
src=$(cd "$(dirname "$0")/.." && pwd -P)
base=/opt/parallax-cp
host=/var/lib/parallax-cp-host
etc=/etc/parallax-cp
data=/var/lib/parallax-cp
exec 9>/run/lock/parallax-cp-install.lock
flock -x 9
if [[ ! -f "$etc/installation" ]]; then
    for path in "$base" "$host" "$etc" "$data" /srv/parallax-cp /usr/local/sbin/parallax-cp /etc/nginx/conf.d/00-parallax-preview.conf /etc/systemd/system/parallax-cp{.service,-ops.socket,-ops@.service}; do
        [[ ! -e "$path" && ! -L "$path" ]] || { echo "Existing resource $path. Inspect it before installing." >&2; exit 1; }
    done
    for name in parallax-panel parallax-build; do
        if getent passwd "$name" >/dev/null || getent group "$name" >/dev/null; then echo "Existing identity $name." >&2; exit 1; fi
    done
    install -d -m 0755 "$etc"
    if ! dpkg-query -W -f='${Status}' nginx 2>/dev/null | grep -q 'install ok installed'; then touch "$etc/fresh-nginx"; fi
    touch "$etc/installation"
fi
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
apt-get -q --no-install-recommends --no-remove -y -o DPkg::Lock::Timeout=90 install nginx php8.3-fpm php8.3-cli php8.3-mysql mysql-server acl python3-venv git openssl ca-certificates curl
for name in parallax-panel parallax-build; do
    getent passwd "$name" >/dev/null || useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$name"
done
install -d -m 0755 "$base" "$base/versions" "$host"
install -d -o root -g parallax-panel -m 0750 "$host/status"
install -d -m 0700 "$host/sites" "$host/backups"
install -d -m 0711 /srv/parallax-cp
install -d -o parallax-panel -g parallax-panel -m 0700 "$data"
version=$(cd "$src" && find panel host tools manage.py requirements.txt -type f ! -path '*/__pycache__/*' ! -name '*.pyc' -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)
release="$base/versions/$version"
if [[ ! -d "$release" ]]; then
    candidate=$(mktemp -d "$base/versions/build.XXXXXXXX")
    tar -C "$src" --exclude='__pycache__' --exclude='*.pyc' -cf - panel host tools manage.py requirements.txt | tar --no-same-owner -xf - -C "$candidate"
    chmod -R u=rwX,go=rX "$candidate"
    chmod 0755 "$candidate"
    mv -T "$candidate" "$release"
fi
python3 -m venv "$base/venv"
"$base/venv/bin/pip" --disable-pip-version-check install -q -r "$release/requirements.txt"
if [[ ! -e "$etc/panel.env" ]]; then
    (umask 077; printf 'PCP_STATE=%s\nPCP_SECRET_KEY=%s\n' "$data" "$(openssl rand -hex 48)" > "$etc/panel.env")
    chgrp parallax-panel "$etc/panel.env"; chmod 0640 "$etc/panel.env"
fi
if [[ ! -e "$etc/operator-password" ]]; then (umask 077; openssl rand -hex 24 > "$etc/operator-password"); fi
as_panel() {
    runuser -u parallax-panel -- /bin/sh -c 'set -a; . /etc/parallax-cp/panel.env; set +a; exec "$@"' sh "$base/venv/bin/python" "$release/manage.py" "$@"
}
as_panel migrate --noinput
as_panel bootstrap_operator < "$etc/operator-password"
ln -s "$release" "$base/.next-$$"
mv -Tf "$base/.next-$$" "$base/current"
install -m 0755 "$src/ops/parallax-cp" /usr/local/sbin/parallax-cp
for unit in parallax-cp.service parallax-cp-ops.socket parallax-cp-ops@.service; do install -m 0644 "$src/ops/$unit" "/etc/systemd/system/$unit"; done
if [[ -f "$etc/fresh-nginx" && -L /etc/nginx/sites-enabled/default && "$(readlink -f /etc/nginx/sites-enabled/default)" = /etc/nginx/sites-available/default ]]; then
    unlink /etc/nginx/sites-enabled/default
fi
printf '%s\n' 'server { listen 127.0.0.1:8443 ssl default_server; ssl_reject_handshake on; }' > /etc/nginx/conf.d/00-parallax-preview.conf
nginx -t
systemctl daemon-reload
systemctl enable --now mysql php8.3-fpm nginx parallax-cp-ops.socket parallax-cp.service
systemctl reload nginx
systemctl restart parallax-cp.service
echo 'Parallax CP is on 127.0.0.1:8740. The operator password is in /etc/parallax-cp/operator-password.'
