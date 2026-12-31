"""Layer per-account Aperture gateways over the Ubuntu PCP pilot.

The operator supplies an explicit JSON plan. Never infer public status from DNS
or a receipt. Use native.py to migrate the initial private nginx origins.
"""
import argparse
import fcntl
import grp
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request

BASE = Path('/etc/pcp-aperture')
BIN = Path('/opt/pcp-aperture')
NG = Path('/etc/nginx/conf.d')
CA = Path('/etc/parallax-cp/backend')
UNIT = Path('/etc/systemd/system')
PROBE = '/_pcp_aperture_ready'
EDGE = 'edge'


def run(*args, **kw):
    return subprocess.run(args, check=True, **kw)


def atomic(path, data, mode=0o600, group=0):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fp:
        fp.write(data.encode() if isinstance(data, str) else data)
        os.fchown(fp.fileno(), 0, group)
        os.fchmod(fp.fileno(), mode)
        fp.flush()
        os.fsync(fp.fileno())
    os.replace(fp.name, path)


def directory(path, group=0):
    path.mkdir(mode=0o750, exist_ok=True)
    os.chown(path, 0, group)
    os.chmod(path, 0o750)


def checked(plan):
    for key in ('guest', 'proxy'):
        if not ipaddress.IPv4Address(plan[key]).is_private:
            raise ValueError('Expected private ingress addresses')
    names, slots, groups = set(), set(), {}
    for s in plan['sites']:
        account, slot = s['account'], s['slot']
        if not re.fullmatch('[a-z][a-z0-9-]{0,18}', account) or account == EDGE:
            raise ValueError('Invalid account')
        if type(slot) is not int or not 1 <= slot <= 32 or slot in slots:
            raise ValueError('Invalid or duplicate slot')
        slots.add(slot)
        groups.setdefault(account, []).append(s)
        for name in [s['host'], *s.get('aliases', [])]:
            if name in names or not re.fullmatch(r'(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,}', name):
                raise ValueError('Invalid or duplicate hostname')
            names.add(name)
        if s.get('preview') and not re.fullmatch(r'pcp[0-9a-f]{12}', s['preview']):
            raise ValueError('Invalid site user')
        if s.get('source') and not re.fullmatch(r'[a-z0-9-]+\.conf', s['source']):
            raise ValueError('Invalid origin configuration name')
        if not (s.get('source') or s.get('preview') or s.get('worker')) or (s.get('public') and not (s.get('source') or s.get('worker'))):
            raise ValueError('An explicit origin is required')
        if s.get('public') and s.get('aliases'):
            raise ValueError('List canonical public hosts individually')
    if not any(s.get('public') and s['host'] == plan['panel'] for s in plan['sites']):
        raise ValueError('The control panel must be explicitly registered')
    if not 1 <= len(slots) <= 32:
        raise ValueError('Expected 1–32 sites')
    return groups


def uid(account):
    return pwd.getpwnam('pcpa-' + account).pw_uid


def gid(account):
    return grp.getgrnam('pcpa-' + account).gr_gid


def identity(account):
    user = 'pcpa-' + account
    try:
        entry = pwd.getpwnam(user)
    except KeyError:
        run('useradd', '--system', '--user-group', '--no-create-home', '--shell',
            '/usr/sbin/nologin', '--home-dir', '/nonexistent', user)
        entry = pwd.getpwnam(user)
    if entry.pw_uid == 0 or entry.pw_shell != '/usr/sbin/nologin' or entry.pw_dir != '/nonexistent' or entry.pw_gid != gid(account):
        raise ValueError('Unexpected gateway account')
    directory(BASE / account, gid(account))
    directory(BASE / account / 'vhosts', gid(account))


def first(sites):
    return min(s['slot'] for s in sites)


def firewall(plan, groups, native=False, staging=False):
    # Only this table is replaced. No system rules, policies or SSH ports change.
    rules = ['table inet pcp_aperture', 'flush table inet pcp_aperture',
             'table inet pcp_aperture {', ' chain input { type filter hook input priority -10; policy accept;',
             f"  ip daddr {plan['guest']} tcp dport 8746 ip saddr != {plan['proxy']} drop",
             f"  ip daddr {plan['guest']} udp dport 8746 drop",
             f"  ip daddr {plan['guest']} tcp dport 8747 drop", ' }',
             ' chain output { type filter hook output priority -10; policy accept;']
    def guard(port, allowed):
        ids = ', '.join(str(v) for v in [0, *allowed])
        rules.append(f'  ip daddr 127.0.0.1 tcp dport {port} meta skuid != {{ {ids} }} reject')
    guard(19300, [])
    web = pwd.getpwnam('www-data').pw_uid
    permitted = [uid(EDGE)]
    if native:
        guard(19340, [])
        permitted.append(uid('preview'))
    if not native or staging:
        permitted.append(web)
    for account, sites in groups.items():
        guard(19200 + first(sites), permitted)
        guard(19300 + first(sites), [])
        for s in sites:
            if native:
                guard(19600 + s['slot'], [uid(account)])
            if native and not staging:
                continue
            if s.get('preview'):
                guard(19400 + s['slot'], [uid(account), web])
            if s.get('source'):
                guard(19500 + s['slot'], [uid(account)])
    return '\n'.join([*rules, ' }', '}', ''])


def renew(plan):
    group = gid(EDGE)
    live = BASE / EDGE / 'live'
    directory(live, group)
    for s in plan['sites']:
        if not s.get('public'):
            continue
        name = s['host']
        leaf = live / name
        directory(leaf, group)
        key, cert = leaf / 'privkey.pem', leaf / 'fullchain.pem'
        if cert.is_file() and key.is_file() and subprocess.call(
                ['openssl', 'x509', '-noout', '-in', cert, '-checkend', '2592000'],
                stdout=subprocess.DEVNULL) == 0:
            continue
        with tempfile.TemporaryDirectory(dir=BASE) as tmp:
            tmp = Path(tmp)
            if not key.exists():
                run('openssl', 'genpkey', '-algorithm', 'EC', '-pkeyopt', 'ec_paramgen_curve:P-256', '-out', tmp/'key')
                atomic(key, (tmp/'key').read_bytes(), 0o640, group)
            run('openssl', 'req', '-new', '-key', key, '-subj', '/CN='+name, '-out', tmp/'request')
            (tmp/'extensions').write_text(
                'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n'
                f"subjectAltName=DNS:{name},IP:{plan['guest']}\n")
            run('openssl', 'x509', '-req', '-in', tmp/'request', '-CA', CA/'ca.crt', '-CAkey', CA/'ca.key',
                '-set_serial', '0x'+secrets.token_hex(16), '-days', '90', '-sha256',
                '-extfile', tmp/'extensions', '-out', tmp/'leaf')
            run('openssl', 'verify', '-CAfile', CA/'ca.crt', '-verify_hostname', name, tmp/'leaf')
            atomic(cert, (tmp/'leaf').read_bytes(), 0o640, group)
    if active(EDGE):
        run('systemctl', 'kill', '-s', 'HUP', 'pcp-aperture@edge.service')


def active(account):
    return subprocess.call(['systemctl', 'is-active', '--quiet', f'pcp-aperture@{account}.service']) == 0


def replace_once(data, pattern, value):
    out, n = re.subn(pattern, lambda _: value, data, flags=re.M)
    if n != 1:
        raise ValueError('Expected exactly one '+pattern)
    return out


def origin(s, text, preview=False):
    host, slot = s['host'], s['slot']
    if not re.search(r'^\s*server_name\s+'+re.escape(host)+r'[ ;]', text, re.M):
        raise ValueError('Origin does not match '+host)
    if not preview:
        # Reuse existing http-level maps, e.g. the Infinity legacy URL map.
        text = text[text.index('server {'):]
        text = replace_once(text, r'^    allow [0-9.]+;\n    deny all;\n', '')
        if s.get('preview'):
            # Preserve WordPress's public canonical redirect on :8443 previews.
            text = text.replace('proxy_set_header Host '+host+';', f'proxy_set_header Host $pcpa_host_{slot};')
            text = replace_once(text, r'proxy_pass https://127\.0\.0\.1:8443;', f'proxy_pass https://127.0.0.1:{19400+slot};')
    port = (19400 if preview else 19500) + slot
    listen = r'127\.0\.0\.1:8443' if preview else r'[0-9.]+:874[1-5]'
    directives = f'''    listen 127.0.0.1:{port} ssl;
    set_real_ip_from 127.0.0.1;
    real_ip_header X-Forwarded-For;
    if ($uri = {PROBE}) {{ return 204; }}'''
    if preview:
        directives += '\n    port_in_redirect off;'
    if '    access_log ' in text:
        text = re.sub(r'(?m)^    access_log (/[^ ;]+);$', r'    access_log \1 combined if=$pcpa_log;', text)
    else:
        directives += '\n    access_log /var/log/nginx/access.log combined if=$pcpa_log;'
    result = replace_once(text, '^    listen '+listen+r' ssl;$', directives)
    if not preview and s.get('preview') and f'$pcpa_host_{slot}' in text:
        result = (f'map $http_host $pcpa_host_{slot} {{ default {host}; '
                  f'{host}:8443 {host}:8443; }}\n' + result)
    return result


def preview_proxy(s, account_port):
    host = s['host']
    names = ' '.join([host, *s.get('aliases', [])])
    return f'''# Managed PCP Aperture preview
server {{
    listen 127.0.0.1:8443 ssl;
    server_name {names};
    ssl_certificate /var/lib/parallax-cp-host/sites/{host}/preview.crt;
    ssl_certificate_key /var/lib/parallax-cp-host/sites/{host}/preview.key;
    location / {{
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_redirect off;
        proxy_next_upstream off;
        proxy_pass http://127.0.0.1:{account_port};
    }}
}}
'''


def write_nginx(changes):
    if not changes:
        return
    saved = {p: p.read_bytes() if p.exists() else None for p in changes}
    try:
        for p, content in changes.items():
            atomic(p, content)
        run('nginx', '-t')
        run('systemctl', 'reload', 'nginx')
    except Exception:
        for p, content in saved.items():
            if content is None:
                p.unlink(missing_ok=True)
            else:
                atomic(p, content)
        run('nginx', '-t')
        run('systemctl', 'reload', 'nginx')
        raise


def origins(sites):
    directory(BASE/'origins')
    parts = [f'map $uri $pcpa_log {{ default 1; {PROBE} 0; }}']
    for s in sites:
        if s.get('preview'):
            f = 'parallax-'+s['preview']+'.conf'
            backup = BASE / 'originals' / f
            if not backup.exists():
                atomic(backup, (NG/f).read_bytes())
            # PCP updates the include as part of its normal nginx -t / rollback.
            include = BASE/'origins'/f
            before = backup.read_text()
            prefix = 'server {\n    listen 127.0.0.1:8443 ssl;\n'
            if not before.startswith(prefix) or not before.endswith('}\n'):
                raise ValueError('Unexpected preview format '+f)
            if not include.exists():
                atomic(include, before[len(prefix):-2])
            rendered = origin(s, before, True)
            parts.append(rendered[:rendered.index('    server_name ')] + f'    include {include};\n}}\n')
        if s.get('source'):
            parts.append(origin(s, (NG/s['source']).read_text()))
    write_nginx({NG/'pcp-aperture-origins.conf': '\n'.join(parts)})


def previews(groups, restore):
    changes = {}
    for sites in groups.values():
        for s in sites:
            if not s.get('preview'):
                continue
            f = 'parallax-'+s['preview']+'.conf'
            old = (BASE/'originals'/f).read_text()
            new = preview_proxy(s, 19200+first(sites))
            if (NG/f).read_text() not in (old, new):
                raise ValueError('Preview has changed, inspect '+f)
            if restore:
                content = (BASE/'origins'/f).read_text()
                changes[NG/f] = 'server {\n    listen 127.0.0.1:8443 ssl;\n'+content+'}\n'
            else:
                changes[NG/f] = new
    write_nginx(changes)


def configure(plan, account, sites, groups, native=False):
    edge = account == EDGE
    port = 0 if edge else first(sites)
    folder = BASE / account
    group = gid(account)
    bind = plan['guest'] if edge else '127.0.0.1'
    proxy = plan['proxy'] if edge else '127.0.0.1'
    pool = dict(mode='round_robin', max_in_flight_per_backend=64 if edge else 48, backends=[])
    env = dict(APERTURE_STREAM_BIND=bind, APERTURE_TRUSTED_PROXY=proxy,
               APERTURE_STREAM_PORT=8746 if edge else 19200+port, APERTURE_ADMIN_PORT=19300+port,
               APERTURE_VHOST_DIR=folder/'vhosts', APERTURE_BALANCER_CONFIG=folder/'pool.json',
               APERTURE_MAX_BODY_BYTES=33554432, APERTURE_MAX_CONNECTIONS=512 if edge else 128,
               APERTURE_CONNECTION_TIMEOUT_SECS=7200, APERTURE_REQUEST_IDLE_TIMEOUT_SECS=120,
               APERTURE_UPSTREAM_RESPONSE_TIMEOUT_SECS=110, APERTURE_DRAIN_TIMEOUT_SECS=120,
               TOKIO_WORKER_THREADS=3 if edge else 2)
    if edge:
        env.update(APERTURE_CERTBOT_LIVE_DIR=folder/'live', APERTURE_ACME_PORT=8747,
                   APERTURE_HTTPS_REDIRECTS='off')
    for s in sites:
        host, slot = s['host'], s['slot']
        if edge:
            target = 19200 + first(groups[s['account']])
        else:
            target = (19600 if native else 19500 if s.get('source') else 19400) + slot
        item = dict(name='route-'+str(slot), site='site-'+str(slot), application_host=host,
                    address='127.0.0.1:'+str(target), health_path=PROBE)
        if not edge and not native:
            item['tls'] = dict(server_name=plan['panel'] if s.get('source') else host,
                               ca_file=str(folder / 'trust.crt'))
        pool['backends'].append(item)
    if not edge and not native:
        atomic(folder/'trust.crt', (CA/'ca.crt').read_bytes()+b'\n'+Path(
            '/var/lib/parallax-cp-host/preview-ca.crt').read_bytes(), 0o640, group)
    cfg = {k: str(v) for k, v in env.items()}
    data = ''.join(f'{k}={v}\n' for k, v in cfg.items())
    if active(account) and (folder/'gateway.env').read_text() != data:
        raise ValueError('Running listener settings changed. Drain before updating '+account)
    atomic(folder/'gateway.env', data, 0o640, group)
    atomic(folder/'pool.json', json.dumps(pool, indent=2)+'\n', 0o640, group)
    for s in sites:
        for name in [s['host'], *s.get('aliases', [])]:
            existing = folder/'vhosts'/name/'site'
            if existing.is_file() and existing.read_text() == 'site-'+str(s['slot']):
                continue
            run(BIN/'aperture', 'vhost:add', name, '--site', 'site-'+str(s['slot']),
                env=cfg, stdout=subprocess.DEVNULL)
            directory(folder/'vhosts'/name, group)
            path = folder/'vhosts'/name/'site'
            os.chown(path, 0, group)
            os.chmod(path, 0o640)


def wait_for(account, sites):
    port = 19300 if account == EDGE else 19300 + first(sites)
    for _ in range(30):
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/server-status?format=json', timeout=2) as response:
                report = json.load(response)
            ready = {r['name'] for r in report['backends'] if r['routing'] == 'available'}
            if ready == {'route-'+str(s['slot']) for s in sites}:
                print(account, 'ready', sorted(ready), flush=True)
                return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError('Gateway not ready: '+account)


def install(plan, groups):
    if (BASE/'plan.json').exists():
        prior = json.loads((BASE/'plan.json').read_text())
        if any(first(groups[a]) != first(sites) for a, sites in checked(prior).items() if a in groups):
            raise ValueError('An active listener must keep its port')
        if any(prior[k] != plan[k] for k in ('proxy', 'guest', 'panel')) or plan['sites'][:len(prior['sites'])] != prior['sites']:
            raise ValueError('Only append sites on a live host')
    directory(BASE/'originals')
    for a in [EDGE, *groups]:
        identity(a)
    for f in [*BIN.glob('pcp-aperture*.service'), *BIN.glob('pcp-aperture*.timer')]:
        atomic(UNIT / f.name, f.read_bytes(), 0o644)
    run('systemctl', 'daemon-reload')
    atomic(BASE/'filter.nft', firewall(plan, groups))
    run('nft', '-c', '-f', BASE/'filter.nft')
    run('systemctl', 'enable', '--now', 'pcp-aperture-filter.service')
    run('systemctl', 'reload', 'pcp-aperture-filter.service')
    origins(plan['sites'])
    for account, sites in groups.items():
        configure(plan, account, sites, groups)
        run('systemctl', 'enable', '--now', f'pcp-aperture@{account}.service')
        wait_for(account, sites)
    public = [s for s in plan['sites'] if s.get('public')]
    configure(plan, EDGE, public, groups)
    renew(plan)
    run('systemctl', 'enable', '--now', 'pcp-aperture@edge.service')
    wait_for(EDGE, public)
    atomic(BASE/'plan.json', json.dumps(plan, indent=2)+'\n')
    run('systemctl', 'enable', '--now', 'pcp-aperture-certificates.timer')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('install', 'renew', 'check', 'previews', 'restore-previews'))
    parser.add_argument('plan', type=Path, nargs='?', default=BASE/'plan.json')
    args = parser.parse_args()
    if (BASE/'native.json').exists() and args.action in ('check', 'renew'):
        os.execv(sys.executable, [sys.executable, '-IB', str(BIN/'native.py'), args.action])
    os.umask(0o077)
    BASE.mkdir(exist_ok=True)
    BASE.chmod(0o711)
    with (BASE/'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        plan = json.loads(args.plan.read_text())
        groups = checked(plan)
        if (BASE/'native.json').exists():
            raise ValueError('Native workers are active. Use native.py.')
        if args.action == 'install':
            install(plan, groups)
        elif args.action == 'renew':
            renew(plan)
        elif args.action in ('previews', 'restore-previews'):
            previews(groups, args.action == 'restore-previews')
        else:
            for name, sites in groups.items():
                wait_for(name, sites)
            wait_for(EDGE, [s for s in plan['sites'] if s.get('public')])


if __name__ == '__main__':
    main()
