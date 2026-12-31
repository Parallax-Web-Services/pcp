# Automatic hosting and HTTPS

## Launch a site

1. As an operator, select **Sites → Add site**. Enter the primary name and any aliases, including www if needed. Choose **Hosting + automatic HTTPS** and the document root for the release. **Directory only** remains the default. **Prepare private hosting** stops after creating the isolated PHP pool, database and preview certificate.
2. Under **Overview**, copy the DNS records to the authoritative DNS provider. The panel never edits the zone. Use the complete owner names shown, or remove the zone suffix if the provider appends it. Include one verification TXT record under `_pcp-verify` for **each** name. Remove conflicting address records. Changing public DNS can send traffic to the proxy before setup finishes. Use a planned cutover for existing sites.
3. Publish a working homepage through the file manager or [deploy a release](DEPLOYMENTS.md). The private preview becomes routable on the guest after activation. A previously prepared private site can opt in from **Overview → Automatic HTTPS** by typing its hosting name.
4. Check **Overview** for progress. Waiting for a release and waiting for DNS retry automatically. The operator can request another check, cancel a waiting setup, or review a paused launch and retry with the current release. Archiving a waiting site cancels its request. Once a check is running, wait for a result before editing the request.
5. When setup completes, verify the public link and remove the TXT records. The primary name serves the site. Aliases redirect permanently to the primary over HTTPS and the panel records each expected redirect. Later changes in **Domains** affect the catalog only. Archiving and deleting catalog entries leave hosting and public routing in place.

This works on the Ubuntu pilot with [Aperture account gateways](ACCOUNT_GATEWAYS.md) and a paired Apache proxy. It handles new static or PHP releases in an unmodified, dedicated PHP preview slot. Keep the original hosting name primary. Use up to nine aliases. Existing public hosts, imported sites, WordPress migrations, custom routes and dedicated route-only installations have separate cutover procedures.

## Pair the public proxy

Use one guest per worker and one worker per guest. The guest must have its public panel hostname and private proxy gateway configured. Register the panel hostname in [Servers](DESTINATIONS.md) with only the public addresses that reach this proxy. Back up the catalog and deploy the panel and host code together. Run the migration as the panel user.

```sh
cd /opt/parallax-cp/current
sudo -u parallax-panel env PCP_ENV_FILE=/etc/parallax-cp/dashboard.env php artisan migrate --force --path=database/migrations/2026_12_31_000018_site_launches.php
```

The proxy needs the guest backend CA, Apache with headers, proxy, proxy_http, rewrite and SSL, Python 3.10+, OpenSSL, dig, an existing Certbot account and an active, enabled certbot.timer. Allow outbound DNS to 1.1.1.1 and 8.8.8.8 and public ports 80 and 443 including probes from the proxy itself. The worker connects to the guest over its private TLS endpoint on port 8746 using the panel hostname. No inbound worker service or SSH credentials are needed.

Generate a unique 32-byte random secret as 64 lowercase hex characters. Use a secret manager or encrypted transport. Install it on the guest at `/etc/parallax-cp/launch.key` owned by root and group parallax-panel, mode 0640. The panel uses the presence of this key to offer automation. Store the matching configuration on the proxy at `/etc/parallax-cp-edge/launch.json` owned by root, mode 0600. Use real, protected directories. Substitute your guest address, public ingress IPs, backend CA path and secret.

```json
{
  "panel": "panel.example.org",
  "guest": "192.168.122.24",
  "ca": "/var/lib/parallax-cp-edge/panel.example.org/backend-ca.crt",
  "addresses": ["REPLACE_WITH_PUBLIC_IP"],
  "key": "REPLACE_WITH_PAIRING_SECRET"
}
```

From the matching release on the proxy, install the worker and check its first run before enabling the timer.

```sh
sudo install -d -o root -g root -m 0755 /opt/parallax-cp-launch
sudo install -o root -g root -m 0644 deploy/launch/*.py /opt/parallax-cp-launch/
sudo install -o root -g root -m 0644 deploy/launch/parallax-cp-launch.* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start parallax-cp-launch.service
sudo systemctl enable --now parallax-cp-launch.timer
```

## Checks and recovery

The worker polls every minute. DNS retries are due after two minutes. Both public resolvers must return the exact TXT proof, agree on the address set for every name, and return only IPs approved by both the panel and the proxy. A CNAME can lead to those IPs. TXT proof must be direct. The guest rechecks the operator, names, destinations, release, private route, generated pool and a 2xx homepage response before issuance. A change can pause the launch.

The proxy rejects conflicting vhosts and certificate lineages. It first serves a random challenge on port 80 and confirms it reaches the expected proxy on each address. It uses [Certbot webroot and a deploy hook](https://eff-certbot.readthedocs.io/en/stable/using.html) for issuance and renewal. After the guest stages the route, the worker verifies its backend TLS, tests public HTTP redirects, HTTPS responses, certificate identity and alias redirects, then confirms the launch. Traffic may reach the site briefly during these tests. On a failed probe it removes its managed vhost and requests guest rollback. Site files and the database remain in place.

Inspect `journalctl -u parallax-cp-launch.service` on the proxy and the guest operations journal after a failure. Retry the **same** request after issuance so the worker can reuse its certificate. Canceling after issuance leaves the certificate for manual review. The worker refuses to adopt a lineage owned by a different request.

The proxy keeps its private journal in `/var/lib/parallax-cp-edge/.launch` and the guest records promotion under the site's root-owned registry. If confirmation is interrupted the timer resumes the same request. Preserve these records and the pairing while reconciling a pending launch. Inspect drift before editing anything. To pause new checks, stop the launch timer and let any running service finish. Leave the certificate renewal timer enabled.
