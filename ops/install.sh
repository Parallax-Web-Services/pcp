#!/usr/bin/env bash
# Install the Laravel operator dashboard and its local hosting service on Ubuntu 24.04.
set -Eeuo pipefail
[[ $(id -u) = 0 ]] || { echo 'Run as root on the target guest.' >&2; exit 1; }
. /etc/os-release
[[ "$ID:$VERSION_ID" = ubuntu:24.04 ]] || { echo 'Ubuntu 24.04 is required.' >&2; exit 1; }
[[ -d /run/systemd/system ]] || { echo 'PCP hosting requires a running systemd instance.' >&2; exit 1; }
src=$(cd "$(dirname "$0")/.." && pwd -P)
base=/opt/parallax-cp
host=/var/lib/parallax-cp-host
etc=/etc/parallax-cp
data=/var/lib/parallax-cp
pool=/etc/php/8.3/fpm/pool.d/parallax-dashboard.conf
ng=/etc/nginx/conf.d
native=false
web=(nginx)
if [[ -f /etc/pcp-aperture/native.json ]]; then
    native=true
    web=()
    python3 -IB /opt/pcp-aperture/native.py check
fi
exec 9>/run/lock/parallax-cp-install.lock
flock -x 9
if [[ ! -f "$etc/installation" ]]; then
    for path in "$base" "$host" "$etc" "$data" /srv/parallax-cp /usr/local/sbin/parallax-cp "$ng/00-parallax-preview.conf" \
        "$pool" "$ng/parallax-dashboard.conf" "$ng/parallax-dashboard-ingress.conf" /etc/systemd/system/parallax-cp{.service,-ops.socket,-ops@.service}; do
        [[ ! -e "$path" && ! -L "$path" ]] || { echo "Existing resource $path." >&2; exit 1; }
    done
    for name in parallax-panel parallax-build; do
        if getent passwd "$name" >/dev/null || getent group "$name" >/dev/null; then echo "Existing identity $name." >&2; exit 1; fi
    done
    install -d -m 0755 "$etc"
    if ! dpkg-query -W -f='${Status}' nginx 2>/dev/null | grep -q 'install ok installed'; then touch "$etc/fresh-nginx"; fi
    touch "$etc/installation"
fi
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
# Branding uploads use GD even on hosts without WordPress.
apt-get -q --no-install-recommends --no-remove -y -o DPkg::Lock::Timeout=90 install "${web[@]}" php8.3-fpm php8.3-cli \
    php8.3-mysql php8.3-mbstring php8.3-xml php8.3-curl php8.3-sqlite3 php8.3-zip php8.3-gd composer mysql-server acl git openssh-client openssl ca-certificates curl bind9-dnsutils
for name in parallax-panel parallax-build; do
    getent passwd "$name" >/dev/null || useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$name"
done
install -d -m 0755 "$base" "$base/versions" "$host"
if [[ ${1:-} == --wordpress ]]; then
    wp_cli="$base/wp-cli-3.0.1.phar"
    wp_hash=9fa301a5a49818abc77f5a0c70656978487cefc53150c1abc3ac2562d733a161
    if ! printf '%s  %s\n' "$wp_hash" "$wp_cli" | sha256sum --check --status 2>/dev/null; then
        wp_tmp=$(mktemp "$base/.wp-cli.XXXXXXXX")
        trap 'rm -f -- "$wp_tmp"' EXIT
        curl --proto '=https' -fLsS --retry 2 -o "$wp_tmp" https://github.com/wp-cli/wp-cli/releases/download/v3.0.1/wp-cli-3.0.1.phar
        printf '%s  %s\n' "$wp_hash" "$wp_tmp" | sha256sum --check --status
        chmod 0644 "$wp_tmp"
        mv -T "$wp_tmp" "$wp_cli"
        trap - EXIT
    fi
fi
install -d -o root -g parallax-panel -m 0750 "$host/status"
install -d -m 0700 "$host/sites" "$host/backups"
install -d -m 0755 /var/spool/parallax-cp-transfers "$etc/transfer-connections"
install -d -o parallax-panel -g parallax-panel -m 0700 /var/spool/parallax-cp-transfers/incoming
install -d -o root -g parallax-panel -m 0750 /var/spool/parallax-cp-transfers/status
install -d -m 0711 /srv/parallax-cp
install -d -o parallax-panel -g parallax-panel -m 0700 "$data" "$data/laravel" "$data/laravel/framework" \
    "$data/laravel/framework/cache" "$data/laravel/framework/cache/data" "$data/laravel/framework/views" \
    "$data/laravel/framework/sessions" "$data/laravel/logs" "$data/laravel/tmp"
if [[ ! -e "$etc/dashboard.env" ]]; then
    (umask 077; {
        echo 'APP_NAME="Parallax CP"'
        echo 'APP_ENV=production'
        echo 'APP_DEBUG=false'
        printf 'APP_KEY=base64:%s\n' "$(openssl rand -base64 32)"
        echo "DB_DATABASE=$data/panel.sqlite3"
        echo "LARAVEL_STORAGE_PATH=$data/laravel"
        echo 'LOG_CHANNEL=stderr'
    } > "$etc/dashboard.env")
    chgrp parallax-panel "$etc/dashboard.env"
    chmod 0640 "$etc/dashboard.env"
fi
if [[ ! -e "$etc/operator-password" ]]; then (umask 077; openssl rand -hex 24 > "$etc/operator-password"); fi
if [[ ! -e "$data/panel.sqlite3" ]]; then install -o parallax-panel -g parallax-panel -m 0600 /dev/null "$data/panel.sqlite3"; fi
parts=(app artisan bin/pcp bin/pcp-nodes bin/pcp-worker bootstrap composer.json composer.lock config database/migrations deploy host ops panel public resources routes tools)
version=$(cd "$src" && find "${parts[@]}" -type f ! -path '*/__pycache__/*' ! -name '*.pyc' ! -path 'bootstrap/cache/*' -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)
release="$base/versions/$version"
work=$(mktemp -d "$base/versions/install.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
if [[ ! -d "$release" ]]; then
    chmod 0711 "$work"
    install -d -m 0755 "$work/build"
    tar -C "$src" --exclude='__pycache__' --exclude='*.pyc' --exclude='bootstrap/cache/*' -cf - "${parts[@]}" | tar --no-same-owner -xf - -C "$work/build"
    install -d "$work/build/bootstrap/cache"
    chown -R parallax-build:parallax-build "$work/build"
    install -d -o parallax-build -g parallax-build -m 0700 /var/cache/parallax-cp-composer
    runuser -u parallax-build -- env COMPOSER_HOME=/var/cache/parallax-cp-composer composer -d "$work/build" install \
        --no-dev --no-interaction --no-scripts --no-plugins --prefer-dist --optimize-autoloader --no-progress
    runuser -u parallax-build -- php "$work/build/artisan" package:discover --no-ansi
    chown -R root:root "$work/build"
    chmod -R u=rwX,go=rX "$work/build"
    mv -T "$work/build" "$release"
    chmod 0700 "$work"
fi
python3 - "$data/panel.sqlite3" "$host/before-laravel.sqlite3" <<'PY'
import os, sqlite3, sys, tempfile
from pathlib import Path
database, snapshot = map(Path, sys.argv[1:])
with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as source:
    tables = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "auth_user" in tables and "pcp_operators" not in tables and not snapshot.exists():
        with tempfile.NamedTemporaryFile(dir=snapshot.parent, delete=False) as scratch:
            tmp = Path(scratch.name)
        try:
            with sqlite3.connect(tmp) as target:
                source.backup(target)
                if target.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                    raise RuntimeError("The pre-upgrade database copy failed its integrity check.")
            os.replace(tmp, snapshot)
        finally:
            tmp.unlink(missing_ok=True)
PY
as_panel() { runuser -u parallax-panel -- env PCP_ENV_FILE="$etc/dashboard.env" php "$release/artisan" "$@"; }
as_panel migrate --force --no-interaction
as_panel pcp:bootstrap-operator < "$etc/operator-password"
as_panel view:cache

install -m 0755 "$src/ops/parallax-cp" /usr/local/sbin/parallax-cp
for unit in parallax-cp-transfers.timer parallax-cp-transfers.service parallax-cp-ops.socket parallax-cp-ops@.service parallax-cp-backend-cert.service parallax-cp-backend-cert.timer; do
    install -m 0644 "$src/ops/$unit" "/etc/systemd/system/$unit"
done
install -m 0644 "$src/deploy/github/parallax-cp-github.service" "$src/deploy/github/parallax-cp-github.timer" /etc/systemd/system/
systemctl daemon-reload
pool_config="$work/pool.conf"
cp "$src/ops/dashboard-pool.conf" "$pool_config"
if [[ -f "$etc/ingress.env" ]]; then
    if ! $native; then bash "$release/ops/backend-tls.sh"; fi
    . "$etc/ingress.env"
    printf 'env[PCP_PUBLIC_HOST] = %s\nenv[PCP_GATEWAY] = %s\nenv[APP_URL] = https://%s\n' "$PCP_PUBLIC_HOST" "$PCP_GATEWAY" "$PCP_PUBLIC_HOST" >> "$pool_config"
    if ! $native; then sed -e "s/@HOST@/$PCP_PUBLIC_HOST/g" -e "s/@GUEST@/$PCP_GUEST_IP/g" -e "s/@GATEWAY@/$PCP_GATEWAY/g" "$src/ops/nginx/ingress.conf.in" > "$work/ingress.conf"; fi
fi
previous=$(readlink -f "$base/current" || true)
old_dashboard=false
if [[ -f /etc/systemd/system/parallax-cp.service ]] && grep -q '/gunicorn ' /etc/systemd/system/parallax-cp.service && systemctl is-active --quiet parallax-cp.service; then
    old_dashboard=true
fi
files=("$pool")
if ! $native; then files+=("$ng/parallax-dashboard.conf" "$ng/parallax-dashboard-ingress.conf" "$ng/00-parallax-preview.conf"); fi
for i in "${!files[@]}"; do
    path=${files[i]}
    if [[ -f "$path" ]]; then
        if [[ "$path" != "$ng/00-parallax-preview.conf" ]] && ! grep -Fq 'Managed by Parallax CP' "$path"; then echo "Unmanaged config $path." >&2; exit 1; fi
        cp -p "$path" "$work/old-$i"
    fi
done
rollback() {
    trap - ERR
    for i in "${!files[@]}"; do
        if [[ -f "$work/old-$i" ]]; then cp -p "$work/old-$i" "${files[i]}"; else rm -f "${files[i]}"; fi
    done
    if [[ -n "$previous" && -d "$previous" ]]; then ln -sfnT "$previous" "$base/current"; fi
    php-fpm8.3 -t && systemctl reload php8.3-fpm || true
    if ! $native; then nginx -t && systemctl reload nginx || true; fi
    if $old_dashboard; then systemctl enable --now parallax-cp.service || true; fi
    exit 1
}
trap rollback ERR
ln -s "$release" "$work/next"
mv -Tf "$work/next" "$base/current"
install -m 0644 "$pool_config" "$pool"
if ! $native; then
    install -m 0644 "$src/ops/nginx/loopback.conf" "$ng/parallax-dashboard.conf"
    if [[ -e "$work/ingress.conf" ]]; then install -m 0644 "$work/ingress.conf" "$ng/parallax-dashboard-ingress.conf"; else rm -f "$ng/parallax-dashboard-ingress.conf"; fi
    if [[ -f "$etc/fresh-nginx" && -L /etc/nginx/sites-enabled/default && "$(readlink -f /etc/nginx/sites-enabled/default)" = /etc/nginx/sites-available/default ]]; then unlink /etc/nginx/sites-enabled/default; fi
    printf '%s\n' 'server { listen 127.0.0.1:8443 ssl default_server; ssl_reject_handshake on; }' > "$ng/00-parallax-preview.conf"
    nginx -t
fi
php-fpm8.3 -t
if $old_dashboard; then systemctl disable --now parallax-cp.service; fi
systemctl enable --now mysql php8.3-fpm "${web[@]}" parallax-cp-ops.socket parallax-cp-transfers.timer
systemctl reload php8.3-fpm
if ! $native; then systemctl reload nginx; fi
for attempt in {1..15}; do
    if curl -fsS --max-time 3 http://127.0.0.1:8740/login -o "$work/sign-in" && grep -Fq 'name="_token"' "$work/sign-in"; then break; fi
    sleep 1
done
grep -Fq 'name="_token"' "$work/sign-in"
if $native; then
    python3 -IB /opt/pcp-aperture/native.py check
elif [[ -f "$etc/ingress.env" ]]; then
    systemctl enable --now parallax-cp-backend-cert.timer
fi
trap - ERR
systemctl enable --now parallax-cp-github.timer
echo 'Laravel operator sign-in is ready on 127.0.0.1:8740.'
