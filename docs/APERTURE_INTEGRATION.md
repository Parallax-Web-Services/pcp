# PCP Aperture integration

## Dependencies

| Component | How PCP uses it |
| --- | --- |
| [Aperture](../upstream/aperture/docs/virtual-hosts.md) | Pinned source for the gateway and isolated static and PHP workers. PCP calls the existing vhost contract. |
| [Cipi core, API and GUI](CIPI_INTEGRATION.md) | Pinned references for evaluating deployment, inventory and job workflows. |
| [Parachute](LEGACY_PILOT.md#how-a-migration-works) | Imports and exports portable manifests and site packages. PCP includes the pilot's converters and review screens. |
| Nucleus and NEBULA | Consume a generated PCP pilot bundle. Their existing integration is downstream of this repository. Native placement and identity are later work. |

`upstreams.lock.json` records the four checkout revisions. The installer and pilot bundle source list excludes their source trees. The existing pilot implementation was recovered from `feature/parachute-pilot` at `c5e06e2`.

## Verify a disposable gateway

Run on Linux as an ordinary user with Rust 1.99.0, Composer, Python 3.10+, PHP-FPM 8.5 and the PHP modules required by Aperture. The static worker uses `bwrap` on PATH. For the PHP worker use Bubblewrap 0.7.0+ with `--size` support. See the [Aperture PHP setup](../upstream/aperture/docs/php-fpm.md).

```sh
git submodule update --init --recursive
python3 tools/check-upstreams.py
(cd upstream/aperture && cargo build --locked --bin aperture --bin aperture-static --bin aperture-php)
php_fixture="$(mktemp -d)"
git -C upstream/aperture archive HEAD demo/php/laravel | tar -xf - --strip-components=3 -C "$php_fixture"
composer install --working-dir="$php_fixture" --no-dev --no-plugins --no-scripts --prefer-dist
python3 tests/aperture_preview.py --php-release "$php_fixture"
```

Pass `--bwrap /absolute/path/to/bwrap` if the PHP worker needs a different Bubblewrap executable. The test uses PCP's CLI plans to park two `.test` hostnames, refuses an early bind and binds when the running gateway reports readiness. It checks repeat bind, the static response and the Laravel request over FastCGI. Then it stops the PHP worker and verifies that its hostname returns 503 while the static site still answers. Processes, registry and sockets stay in the disposable test environment and listeners bind to loopback.

The dashboard tests run with `python3 -m unittest discover -s tests` after `composer install` in the PCP root. They cover operator access, Parachute review, CSRF and planner parity with the CLI. Run `python3 -m unittest panel.tests` for the import and packaging logic.

## Install a dedicated native host

Use a dedicated Ubuntu 24.04 systemd guest. Build the pinned gateway as above. Prepare a pool using PCP's plan and a site allowlist. For a static example with a worker on loopback port 19001, use these files.

```json
{
  "mode": "round_robin",
  "backends": [
    {
      "name": "landing-1",
      "site": "landing",
      "address": "127.0.0.1:19001",
      "health_path": "/index.html",
      "application_host": "landing.pcp.test"
    }
  ]
}
```

```json
{
  "routes": {
    "landing.pcp.test": {"site": "landing", "health_path": "/index.html"}
  }
}
```

```sh
sudo bash ops/native/install.sh upstream/aperture/target/debug/aperture pool.json sites.json
sudo systemctl enable --now pcp-native-gateway.service pcp-native-ops.socket
```

The installer reserves `/opt/pcp-native`, `/etc/pcp-native`, `/var/lib/pcp-native` and the PCP native unit names. It preserves the installed configuration and state on repeat runs. Pass the installed pool and site files when upgrading binaries. Restart the gateway to load a changed pool. This pin binds data and administration to loopback ports 18080 and 18081.

The site worker is operator-managed. On Ubuntu guests that restrict unprivileged user namespaces through AppArmor, assign `pcp-native-site` to the specific worker unit. The profile permits the worker launcher to create the namespaces used by Bubblewrap. Bubblewrap still isolates the workload and drops its capabilities.

```sh
sudo apt-get install bubblewrap
sudo install -m 0644 ops/native/pcp-native-site.apparmor /etc/apparmor.d/pcp-native-site
sudo apparmor_parser -r /etc/apparmor.d/pcp-native-site
sudo install -m 0755 upstream/aperture/target/debug/aperture-static /opt/pcp-native/bin/aperture-static
sudo systemd-run --unit=pcp-landing --uid=pcp-edge --property=AppArmorProfile=pcp-native-site \
  /opt/pcp-native/bin/aperture-static /absolute/path/to/public --port 19001
```

Use a readable, immutable public release directory. For a Laravel PHP worker, apply the same unit profile as needed and put the PHP-FPM socket where the gateway can access it outside `/tmp`.

With the worker running, request activation in another terminal. Supply a unique key and reuse it to recover the same operation after a timeout or a retryable response.

```sh
pcp_key="$(openssl rand -hex 16)"
sudo /opt/pcp-native/bin/pcp-native activate landing.pcp.test --key "$pcp_key"
sudo /opt/pcp-native/bin/pcp-native status OPERATION_ID
curl --noproxy '*' -H 'Host: landing.pcp.test' http://127.0.0.1:18080/
```

The root-owned socket uses Unix peer credentials. The service runs as `pcp-edge` and accepts exact hostnames from the installed allowlist. It records the request before parking or binding, retries an interrupted operation under its original ID and confirms both Aperture readiness and a successful HTTP response. A verified receipt records the last successful operation. Use the gateway's live status for current health. Retrying with the same key returns that receipt. Gateway logs and host-operation errors go to the systemd journal.

### Connect the local dashboard

Run the Laravel dashboard under the dedicated `pcp-panel` account created by the native installer. Give that account access to its application files, SQLite catalog and storage as in the [local dashboard setup](../README.md#run-the-dashboard-locally). Set `PCP_NATIVE_OPS_SOCKET=/run/pcp-native-panel.sock` in the dashboard process environment and enable the panel socket.

```sh
sudo systemctl enable --now pcp-native-panel.socket
```

Use this socket with one local dashboard installation. It verifies the dashboard service UID, and Laravel passes the signed-in staff operator's ID from the session. Each operator sees their own latest activation receipt. Local CLI receipts remain in the journal under their existing principal when upgrading.

The **Sites** directory includes configured routes and sites added from Parachute. To bring in an existing site, upload the inventory, review its checklist, add it to the directory and open the site. Select **Activate route** when the hostname is in the host allowlist and its worker is prepared. **Retry activation** reuses the same operation when the host reports a retryable or interrupted outcome. Complete the migration checklist, data transfer and runtime compatibility checks before directing production traffic.

An Ubuntu 24.04.5 guest upgrade preserved an existing CLI receipt, denied a socket caller with the group but a different UID, and served a static site through Aperture after activating it from a Parachute inventory in Laravel.

Run `python3 tests/native_host.py` to verify staging, idempotency and interruption recovery against the pinned binaries in a temporary directory. To inspect an install layout without system changes, pass `--stage DIRECTORY` with a pre-existing temporary directory.

The dedicated Ubuntu 24.04.5 guest rehearsal verified systemd socket authorization, refusal before readiness, static serving with AppArmor active, installer replay and operation persistence across a gateway restart.

To take a dedicated host out of service, disable the local operator and dashboard sockets and stop the gateway after moving its traffic. Site workers are supervised separately. Preserve `/etc/pcp-native` and `/var/lib/pcp-native` for recovery or upgrade.

## Native implementation sequence

| Work | Acceptance |
| --- | --- |
| PCP-001 and PCP-002 route planning and serving proof | The authenticated panel and CLI agree on the plan. A pinned Aperture gateway serves an isolated static worker and a Laravel PHP worker after readiness. |
| PCP-001 host installation and operations | The Ubuntu 24.04 systemd rehearsal verified the gateway and local activation service. The dashboard can submit an allowed route and show its operator's receipt. The disposable test also covers recovery after interruption. |
| PCP-002 native site lifecycle | Create, inspect, switch and remove PCP-owned releases. Aperture tracks ownership-checked hostname removal and durable per-site access and error logs as prerequisites. Verify isolation, recorded health and continued service for unrelated routes. |
| PCP-003 through PCP-005 stateful workflows | Verify durable MySQL and uploads, DNS export, TLS issuance and renewal, and backup and restore against the native serving path. |

The current PHP launcher uses private, temporary storage. Persistent sessions, uploads, database connectivity and arbitrary PHP rewrites require a qualified runtime setup before migrating stateful applications. The [engineering baseline](ENGINEERING_BASELINE.md) carries the complete release criteria.

## First shared-hosting acceptance

PCP owns Parachute import, operator permissions and receipts, scoped MySQL provisioning, and backup and restore orchestration. Aperture owns HTTPS, vhost readiness, runtime isolation, gateway limits and observed serving status. [Aperture integration contract](https://github.com/Parallax-Web-Services/aperture/blob/29ca9b06bb8f0ff87a90b0d2791c3389bcf7a7a9/docs/integration-contracts.md#parallax-control-panel)

On one dedicated host, prove WordPress and an unrelated static site together. Migrate posts and uploads, restart and verify persistence, send a backup off host, then restore to an isolated destination while the static site keeps answering. Native WordPress requires its PHP entry points and static routing, private access to its scoped MySQL database, and a durable uploads mount.
