"""Change one existing PCP Apache route with validation and automatic rollback."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time


def run(*args):
    subprocess.run(args, check=True)


def replace(path, content):
    stat = path.stat()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        os.fchown(tmp.fileno(), stat.st_uid, stat.st_gid)
        os.fchmod(tmp.fileno(), stat.st_mode & 0o777)
        tmp.write(content.encode())
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


def change(original, name):
    if f'ServerName {name}\n' not in original or not all(k in original for k in (
        'SSLProxyVerify require', 'SSLProxyCheckPeerName on', 'SSLProxyCheckPeerExpire on',
        'RequestHeader set X-Forwarded-For "expr=%{REMOTE_ADDR}"', 'ProxyAddHeaders Off')):
        raise ValueError('Unexpected proxy policy')
    match = re.search(r'(?m)^    ProxyPass / https://([0-9.]+):874[1-5]/ connectiontimeout=5 timeout=105$', original)
    if not match or original.count('    ProxyPass / ') != 1:
        raise ValueError('Expected one PCP backend')
    new = re.sub(r'ProxyPreserveHost (?:Off|On)', 'ProxyPreserveHost On', original)
    new = new.replace(match[0], f'    ProxyPass / https://{match[1]}:8746/ connectiontimeout=5 timeout=105 disablereuse=On')
    new, n = re.subn(r'(?m)^    ProxyPassReverse / https://'+re.escape(match[1])+r':874[1-5]/$',
                     f'    ProxyPassReverse / https://{match[1]}:8746/', new)
    if n != 1:
        raise ValueError('Unexpected reverse proxy configuration')
    return new


def check(host, ip, path, status, redirect, switched):
    headers = subprocess.check_output(['curl', '-fsS', '--max-time', '12', '--resolve', f'{host}:443:{ip}',
        '-D', '-', '-o', '/dev/null', f'https://{host}{path}'], text=True).splitlines()
    fields = {k.lower(): v.strip() for k, _, v in (h.partition(':') for h in headers[1:])}
    return (headers[0].split()[1] == str(status) and
            (fields.get('server') == 'Aperture') == switched and
            (not redirect or fields.get('location') == redirect))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('operation', choices=['activate', 'revert'])
    parser.add_argument('conf')
    parser.add_argument('host')
    parser.add_argument('ip')
    parser.add_argument('status', type=int)
    parser.add_argument('--path', default='/')
    parser.add_argument('--redirect')
    args = parser.parse_args()
    if not re.fullmatch('pcp-[a-z0-9-]+[.]conf', args.conf):
        raise ValueError('Expected a PCP site configuration')
    path = (Path('/etc/apache2/sites-enabled')/args.conf).resolve(strict=True)
    saved = Path('/var/backups/pcp-aperture') / args.conf
    saved.parent.mkdir(mode=0o700, exist_ok=True)
    current = path.read_text()
    activating = args.operation == 'activate'
    if not saved.exists() and activating:
        change(current, args.host)
        with saved.open('x') as f:
            f.write(current)
    old = saved.read_text()
    new = change(old, args.host)
    if current != (old if activating else new):
        raise ValueError('Configuration drift or already switched. Inspect before changing.')
    def healthy(switched):
        return check(args.host, args.ip, args.path, args.status, args.redirect, switched)
    if activating and not healthy(False):
        raise RuntimeError('Baseline failed')
    try:
        replace(path, new if activating else old)
        run('apache2ctl', 'configtest')
        run('systemctl', 'reload', 'apache2')
        for _ in range(5):
            time.sleep(0.5)
            if healthy(activating):
                print(args.host, args.operation, 'verified', saved)
                return
        raise RuntimeError('Route verification failed')
    except BaseException:
        replace(path, current)
        run('apache2ctl', 'configtest')
        run('systemctl', 'reload', 'apache2')
        raise


if __name__ == '__main__':
    main()
