# Account gateways for a PCP pilot

Use this layout on an Ubuntu PCP host with an existing [private HTTPS ingress](LEGACY_PILOT.md) and working site configurations. The [dedicated native installer](APERTURE_INTEGRATION.md) is a separate deployment path.

## Native application origins

After migrating an Ubuntu pilot, public traffic goes through these services.

```text
Public Apache virtual host
  → TLS to the guest Aperture gateway
  → account Aperture gateway
  → isolated site worker
  → static files or the site's PHP-FPM socket
```

The external proxy and public DNS remain unchanged. A private Aperture gateway handles preview TLS on loopback port 8443. It connects to the same account gateways. A separate local dashboard worker listens on 8740. The systemd template for workers uses an empty root with read-only binds for the executable, runtime libraries, one profile, the site's release tree and at most one FPM socket. The dashboard can also bind an explicitly configured private review directory. Each PHP pool retains its identity and data.

### Migrate an existing account gateway host

1. Build the pinned Linux x86-64 Aperture executable and install it as `/opt/pcp-aperture/origin`. Keep the running gateway executable in place. Copy the matching files from [ops/account-gateways](../ops/account-gateways/) into that root-owned directory. Check the shared libraries against the unit's bind list.
2. Copy `/etc/pcp-aperture/plan.json` to `candidate.json` beside it with mode 0600. Keep every prior site field and add one `worker` object to each entry. Treat these files as secrets. Translate and review all custom application rules before routing traffic. New worker profiles do not read nginx configuration.
3. Run the following on the guest as root. Stage retains the original routes, unit files and firewall for rollback. The candidate preview listener is on 18443. Private site worker ports use 19600 plus the site slot. Test the expected Host on loopback as root. Compare real responses, authorization, redirects, cookies, byte ranges, caching and error paths with the old routes.

```sh
cd /opt/pcp-aperture
python3 -IB native.py stage
python3 -IB native.py route panel
```

4. Verify operator login, OAuth discovery, assets and logout on the public panel. Use `route ACCOUNT` one account at a time and check the gateway status counters. Confirm no unrelated service uses the old listeners. Run `python3 -IB native.py finish` to verify all routes, retire nginx and its old certificate timer, and switch local services. Run `python3 -IB native.py check` and repeat the application checks. Confirm nginx is inactive and disabled.
5. Deploy the matching PCP host code. The active root-only `/etc/pcp-aperture/native.json` selects Aperture for site activation, certificate renewal and pilot upgrades. The daily Aperture timer manages both the ingress certificates and preview leaves. A new private site's first activation reserves its own account and slot. Public exposure requires explicit operator configuration. Check worker mounts after changing a pool or restarting FPM.

| Worker example | Purpose |
| --- | --- |
| `{"mode":"panel"}` | Dashboard and discovery endpoints |
| `{"mode":"infinity","redirects":{"contact.php":"/contact/"},"rules":[{"params":{"page_id":"7"},"target":"/visit/"}]}` | Publication with ordered query and path redirects |
| `{"mode":"wordpress","deny_prefixes":["cgi-bin/"]}` | WordPress with additional denied directories |
| `{"mode":"wordpress","owner_only":true}` | Require the site's fixed private session script before serving protected requests |
| `{"mode":"php"}` | Existing PHP or HTML site |
| `{"mode":"front_controller"}` | All requests go to the PHP index |
| `{"mode":"redirect","destination":"https://example.test/"}` | Permanent redirect |

Use one preview name per account on this pilot. A public name and a different private preview can share an account. The filter permits only root and the owning account to reach each site worker. The administrative listeners are root-only. The edge and preview services use separate identities and certificate directories. Preserve the old packages and origin files until the rollback window closes.

### Roll back a migration

Run `python3 -IB /opt/pcp-aperture/native.py rollback` as root while the host registry still matches the migration snapshot. The helper restores the old port restrictions before nginx starts, verifies the previous account targets and then stops the native workers. It refuses to overwrite an expanded registry. Reconcile any later site changes first. Check certificate validity, login, protected media and each preview after recovery.

## Initial pilot with nginx origins

The following instructions cover the original migration stage, before switching to the native workers.

```text
Public Apache virtual host
  → verified TLS, original Host and a single observed client IP
  → shared Aperture listener on the guest
  → account Aperture listener on loopback
  → certificate-verified private nginx origin
  → static release or the existing site PHP-FPM pool
```

The public proxy keeps the public certificates, canonical redirects and unrelated sites. The shared Aperture gateway has a registry of public names only. Each account service has a separate Unix identity, hostname registry, configuration, health report, CPU quota, memory limit, connection limits and journal. Accounts can share one instance across several names. Give a site its own account identifier for a dedicated instance. Each application retains its existing site root, access policy, PHP identity and storage. The service limits cover the gateway process. The shared nginx workers, PHP-FPM pools and database have separate resource controls.

PCP continues to use the pilot operations socket. The optional local preview switch keeps the original TLS names and port 8443. nginx terminates preview TLS on loopback, forwards the request through the account gateway, and serves the application on a separate origin port. Private previews do not gain any public binding. Archived sites and DNS stay unchanged.

## Prepare a plan

Use a root-owned JSON file outside the web root. Start with the panel only. Replace the example names, addresses and configuration files with the existing installation's values.

```json
{
  "guest": "192.168.122.24",
  "proxy": "192.168.122.1",
  "panel": "panel.example.org",
  "sites": [
    {"account": "panel", "slot": 1, "host": "panel.example.org", "source": "parallax-dashboard-ingress.conf", "public": true}
  ]
}
```

- Assign a unique slot from 1 through 32. The lowest slot in each account determines its listener. Append new sites without moving existing slots. Names must be unique.
- A public route requires an explicit `public` flag and an existing `source` file in `/etc/nginx/conf.d`. The installer supports the PCP private ingress format with a dedicated TLS listener on ports 8741–8745, a gateway allow rule and a deny rule. Keep the original files for rollback and any shared maps. Review the generated configuration when adding custom directives.
- A prepared site can use `"preview": "pcp123456789abc"` to select its existing PCP Unix user and preview configuration. For a WordPress site with an ingress wrapper, provide both `source` and `preview`. A preview-only site can register additional exact names with `aliases`. Keep public aliases on the canonical redirect proxy.
- Public origin certificates must validate against the PCP backend CA for the panel name. Preview origins use their site's name and the preview CA. The operator maintains the plan and refreshes the origins after changes to the source wrappers. Importing a site or editing DNS never publishes a new route automatically.

## Stage and check the guest

Build the pinned source on a compatible Linux system with Rust 1.99.0. Install the resulting executable, the installer and units from [ops/account-gateways](../ops/account-gateways/) as root-owned files in `/opt/pcp-aperture`. Keep the directory traversable by service users and writable only by root. The guest needs systemd, nftables, nginx with the real IP module, OpenSSL and Python 3. Deploy the matching PCP release so site configuration changes update private origin includes.

```sh
(cd upstream/aperture && CARGO_PROFILE_RELEASE_STRIP=symbols cargo build --locked --release --bin aperture)
# On the guest with the executable, units, installer and plan in place
sudo python3 -I /opt/pcp-aperture/install.py install /root/panel.json
sudo python3 -I /opt/pcp-aperture/install.py check
sudo journalctl -u pcp-aperture@panel -n 20
```

Check that the following ports are free before first installation. The guest's dedicated nftables table allows only the configured proxy to reach TCP 8746, blocks UDP 8746 and the auxiliary ACME listener on 8747, and restricts loopback access by Unix user. Preserve these rules when reloading a host firewall. Never flush the ruleset on an active guest.

| Listener | Port |
| --- | --- |
| Shared gateway status | 19300 |
| Account HTTP and status | 19200 and 19300 plus the account's first slot |
| Site preview origin | 19400 plus the site slot |
| Private ingress origin | 19500 plus the site slot |

The proxy must overwrite X-Forwarded-For with one observed address. Client-supplied lists are rejected at the private gateway. Both tiers use exact host bindings. The shared gateway loads per-name SNI certificates from the guest's private CA. A daily systemd timer renews leaves with less than 30 days left and reloads the gateway. Status pages contain request paths and must remain operator-only. The local readiness URI checks the serving path to an origin listener. Check actual pages and application behavior separately.

## Activate one public route at a time

From the public proxy, use curl with the backend CA, the public URL, `--connect-to panel.example.org:443:192.168.122.24:8746` and an explicit test client IP in X-Forwarded-For. Verify the login page, redirect target and assets. Compare authenticated access, redirects, privacy headers and media ranges as appropriate. The switch helper requires Apache's existing verified TLS policy and one matching PCP backend. It backs up each configuration under `/var/backups/pcp-aperture`, disables backend connection reuse across SNI names, tests the configuration and checks the specified public IP after a graceful reload.

```sh
sudo python3 switch-edge.py activate pcp-panel-https.conf panel.example.org 192.0.2.10 302 --redirect https://panel.example.org/login
```

Verify operator login and logout before appending sites to the plan. Re-run guest installation with the expanded file and check each account before switching its public route. On the guest, activate local previews with `sudo python3 -I /opt/pcp-aperture/install.py previews`. Compare the original status, redirect and privacy headers on port 8443. Check the per-backend counters on the account's loopback `/server-status?format=json` page. A successful response alone cannot identify the serving process.

## Rollback

Restore local previews first for sites whose original ingress delegates to port 8443. The guest keeps the original preview configurations and the current site policy under `/etc/pcp-aperture`. Restore an individual proxy route with the same arguments used during activation.

```sh
sudo python3 -I /opt/pcp-aperture/install.py restore-previews
# On the public proxy
sudo python3 switch-edge.py revert pcp-panel-https.conf panel.example.org 192.0.2.10 302 --redirect https://panel.example.org/login
```

The helper refuses to overwrite a changed proxy configuration. Compare and reconcile any later edits manually. Verify the original backend before stopping an unused gateway. Reinstalling the same plan updates the routing files and reloads certificates. Binary upgrades require a separate supervised restart.
