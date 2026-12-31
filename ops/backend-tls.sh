#!/usr/bin/env bash
# Renew the TLS leaf used on the private link between the public proxy and the dashboard.
set -euo pipefail
[[ ! -f /etc/pcp-aperture/native.json ]] || exit 0
etc=/etc/parallax-cp
[[ -f "$etc/ingress.env" ]] || exit 0
. "$etc/ingress.env"
python3 - "$PCP_GUEST_IP" "$PCP_GATEWAY" "$PCP_PUBLIC_HOST" <<'PY'
import ipaddress, re, sys
for address in sys.argv[1:3]:
    ipaddress.IPv4Address(address)
host=sys.argv[3]
if len(host)>253 or len(host.split('.'))<2 or not all(re.fullmatch(r'[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?',part) for part in host.split('.')):
    sys.exit("Invalid public hostname.")
PY
umask 077
dir="$etc/backend"
install -d -m 0700 "$dir"
exec 8>"$dir/renew.lock"
flock -x 8
work=$(mktemp -d "$dir/.issue.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
if [[ ! -e "$dir/ca.crt" ]]; then
    [[ -e "$dir/ca.key" ]] || openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$dir/ca.key"
    openssl req -new -x509 -sha256 -days 3650 -key "$dir/ca.key" -subj '/CN=Parallax CP backend CA' \
        -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' -addext 'keyUsage=critical,keyCertSign,cRLSign' -out "$work/ca.crt"
    mv "$work/ca.crt" "$dir/ca.crt"
fi
if [[ -f "$dir/server.crt" ]] && openssl x509 -in "$dir/server.crt" -checkend 2592000 -noout >/dev/null \
    && openssl verify -CAfile "$dir/ca.crt" -verify_hostname "$PCP_PUBLIC_HOST" "$dir/server.crt" >/dev/null \
    && openssl verify -CAfile "$dir/ca.crt" -verify_ip "$PCP_GUEST_IP" "$dir/server.crt" >/dev/null; then
    exit 0
fi
[[ -e "$dir/server.key" ]] || openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$dir/server.key"
openssl req -new -key "$dir/server.key" -subj "/CN=$PCP_PUBLIC_HOST" -out "$work/request"
cat > "$work/extensions" <<EOF
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectAltName=DNS:$PCP_PUBLIC_HOST,IP:$PCP_GUEST_IP,DNS:$PCP_GUEST_IP
EOF
openssl x509 -req -in "$work/request" -CA "$dir/ca.crt" -CAkey "$dir/ca.key" -set_serial "0x$(openssl rand -hex 16)" \
    -extfile "$work/extensions" -sha256 -days 90 -out "$work/server.crt"
openssl verify -CAfile "$dir/ca.crt" -verify_ip "$PCP_GUEST_IP" "$work/server.crt"
mv "$work/server.crt" "$dir/server.crt"
if [[ "${1:-}" = --reload ]]; then nginx -t && systemctl reload nginx; fi
