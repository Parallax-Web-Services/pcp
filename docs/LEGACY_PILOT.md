# PCP legacy hosting pilot

The former `feature/parachute-pilot` branch packaged this Ubuntu 24.04 pilot at `c5e06e2`. The installer in this guide configures Nginx. Its optional public dashboard configuration also uses Apache. Run these installation steps only on a dedicated pilot guest. See the [current PCP scope](../README.md) for the Aperture integration.

Parallax Control Panel (PCP, or Parallax CP) hosts PHP applications. Laravel Forge is the baseline for server and deployment workflows. PCP borrows the domain-centered interface and account-by-account migration workflow from cPanel and Plesk. Parachute is the migration path from all three platforms.

The pilot runs on one Ubuntu 24.04 server. An operator can review a Parachute plan, restore a PHP/MySQL site to a private hostname, sign in to the application, deploy a Git release, and test a rollback. The hosting scope covers web traffic, uploads, databases and scheduled jobs. Organizations keep their existing mail and authoritative DNS services.

## How a migration works

1. **Capture the source inventory.** Use a file from one source server. In PCP, open **Parachute imports** and choose its format. PCP shows the domains before creating any hosting resources.

   | Source | Input to PCP | Coverage |
   | --- | --- | --- |
   | Laravel Forge | Site-list JSON, either `sites` or JSON:API `data` | Site names, reported aliases and PHP versions. Review all pages. |
   | cPanel / WHM | JSON from `whmapi1 --output=json listaccts want=domain` | Primary account domains. The local capture below also works when WHM cannot list accounts. |
   | Plesk | Output of `plesk bin site --list`, one domain per line | Site names. Reconcile aliases, subscriptions and runtime settings on the source. |
   | Parachute | A `parachute.hosting-migration.v1` JSON manifest | Inventory and per-site checks from the offline planner. Choose **My own server or VM** there for a self-hosted PCP destination. |

   Source formats are documented by their vendors. [Forge API](https://laravel.com/forge/docs/api-reference/introduction) · [Forge legacy site list](https://forge.laravel.com/api-documentation#list-sites) · [WHM listaccts](https://api.docs.cpanel.net/openapi/whm/operation/listaccts/) · [Plesk domain inventory](https://support.plesk.com/hc/en-us/articles/26026288320535-How-to-list-all-domain-names-via-CLI) · [Parachute hosting planner](https://github.com/Parallax-Web-Services/parachute/blob/master/hosting.html)

2. **Review one site.** Open its migration checklist. Check the PHP version and extensions, document root, aliases, redirects, database, uploads and jobs against the source. Checkmarks are editable in PCP and included in the downloaded manifest. **Add to site directory** creates catalog entries. Use **Prepare private site** for an empty site, or choose a fresh preview hostname for a content import.

3. **Build the content package.** Start from the application's Git repository or commit a reviewed copy of its web tree to a new local repository. Include the dependencies and build outputs that the application needs. For a legacy web root, preserve the `public_html/` or `httpdocs/` directory. Export a single-schema MySQL dump that can load into a differently named schema under a site-scoped account. Review source-specific definers and stage database events disabled until their intended start time. Supply the uploads separately. The package contains the selected commit, database and uploads and belongs in private storage.

   ```sh
   python3 tools/parachute-pack.py --plan plan.json --site billing.example.org \
     --repository ./billing --ref HEAD --webroot public_html \
     --database ./billing.sql --uploads ./uploads --output ./billing-package
   ```

4. **Restore to a private preview.** Transfer the package directory over the existing management connection. On the guest, run the command below. PCP verifies file checksums, restores code and data under a new site identity, and activates the release when the restore finishes. Resubmitting the same package to that preview is safe. The restored application must use its assigned database and uploads settings.

   ```sh
   sudo parallax-cp import-site /private/billing-package billing-preview.example.test
   ```

5. **Rehearse and cut over.** Sign in on the preview, compare data and uploads, test a write, deploy a new commit, run the site's jobs and roll back. Before moving traffic, arrange public routing and certificate renewal, pause source writes and jobs, and reconcile the final delta. The operator owns production cutover, traffic rollback and eventual retirement of the source.

The capture and packaging tools run on a workstation with Python 3.10+ and Git. Get them from **Download Parachute tools** on the import page, or run them from this checkout. This example reads the cPanel host's primary domain fields over an existing SSH connection. The same converter accepts `forge`, `whm`, `plesk` and `parachute` files.

```sh
set -o pipefail
ssh source-host 'sh -s' < tools/cpanel-domains.sh |
  python3 tools/parachute-manifest.py cpanel-domains - --output plan.json
```

## Run the Laravel dashboard

Nucleus and NEBULA builds include the Parallax Control Panel application, Composer lockfile, Parachute tools and Ubuntu hosting installer inside the executable. On any Linux or WSL2 node, `nucleus pcp info` prints the bundled revision and digest. Run `nucleus pcp export pcp.tar.gz` to copy the source package to another machine. The same commands are available under `nebula pcp`.

On a dedicated Ubuntu 24.04 guest with systemd, run `sudo nucleus pcp install` or `sudo nebula pcp install`. Both use the same installer, operator account and hosting catalog. Installation fetches Ubuntu packages through APT and Laravel dependencies through Composer. The default dashboard listens on guest loopback.

To update the bundled revision, run `python3 distribution/bundle.py ../nucleus/internal/pcpbundle ../nebula/internal/pcpbundle` from a committed PCP checkout. Commit the generated Go source and archive in each consumer. Their regular source builds and release packages then carry the same PCP revision, including installations that copy only the executable.

On a dedicated Ubuntu 24.04 guest with current package indexes, run `sudo bash ops/install.sh` from this checkout. Laravel 13 and Blade serve the dashboard under a dedicated PHP 8.3-FPM pool. Laravel owns sign-in, sessions, site management, and Parachute reviews. Python handles the portable inventory format, site packaging, and privileged host operations. The installer preserves the SQLite catalog and existing operator passwords when upgrading the original dashboard. The guest loopback listener is also available through SSH.

```sh
ssh -N -L 127.0.0.1:8740:127.0.0.1:8740 your-server
```

Sign in as `operator`. A guest administrator can read the generated password at `/etc/parallax-cp/operator-password`. Site lists, inventories, downloads and host actions require an active staff session. Sign-in is rate-limited. The HTTPS listener sets a secure, HTTP-only session cookie, and the framework protects form submissions against cross-site requests.

Each prepared domain has its own Unix account, PHP pool, MySQL schema, session store and uploads directory. The application receives `PCP_DB_SOCKET`, `PCP_DB_USER`, `PCP_DB_NAME` and `PCP_UPLOADS` in its environment. MySQL authenticates the local Unix identity. The initial runtime supports PHP 8.3 with a `public`, `public_html` or `httpdocs` document root and a release containing regular files and directories.

### Serve the operator dashboard through Apache

On the installed guest, create a root-owned `/etc/parallax-cp/ingress.env` with `PCP_PUBLIC_HOST` (the dashboard FQDN), `PCP_GUEST_IP` (the guest's private IPv4 address) and `PCP_GATEWAY` (the proxy's private IPv4 address). Run the installer again. Nginx accepts TLS connections to private port 8741 from that gateway. A systemd timer renews the guest's backend certificate.

On the Apache server, use the HTTP and HTTPS virtual-host templates in `ops/apache/`. Substitute the hostname for `@HOST@` and the private guest address for `@GUEST@`. Enable `rewrite`, `ssl`, `headers` and `proxy_http`. The HTTP virtual host serves ACME challenges from `/var/lib/parallax-cp-edge/HOST/acme`. Obtain a Certbot webroot certificate named for the public hostname, with an Apache reload deploy hook. Copy the guest's public `/etc/parallax-cp/backend/ca.crt` to the proxy at `/var/lib/parallax-cp-edge/HOST/backend-ca.crt`. The HTTPS virtual host verifies the guest's certificate before forwarding requests. Run `apachectl configtest` before a graceful reload, then check `certbot renew --dry-run --cert-name HOST`.

## Operate a site

- **Releases.** Create a Git bundle with `git bundle create site.bundle --all`. On the guest, use `sudo parallax-cp deploy DOMAIN site.bundle FULL_COMMIT`. **Activate release** in the site view switches between installed commits. Uploads, sessions and database changes survive switching code. Database schema changes need their own compatibility and reversal plan.
- **Scheduled jobs.** Open **Scheduled jobs** in a deployed site to enable or disable a PHP script or `artisan` command. Jobs run as the site user on a UTC timer. PCP checks that enabled jobs' entry points exist before switching releases.
- **Backup and restore.** `sudo parallax-cp backup DOMAIN` returns a snapshot ID. `sudo parallax-cp restore-copy DOMAIN SNAPSHOT FRESH_DOMAIN` restores the active release, MySQL dump and uploads under a different site identity. Job definitions travel with the backup and await review on the restored site. For a consistent snapshot across files and MySQL, pause application writes and jobs during the capture.
- **Preview certificates.** Site previews listen on guest loopback port 8443, using the site's hostname for TLS. Trust the host's `/var/lib/parallax-cp-host/preview-ca.crt` for preview requests. `sudo parallax-cp renew-preview DOMAIN` issues a replacement certificate and reloads Nginx.

## Product milestones

| Workflow | Working in this release | Next targets |
| --- | --- | --- |
| Forge server management | One managed Ubuntu guest, staff login, site isolation | Server onboarding, host health, team roles and an audit trail |
| Forge applications and deployments | PHP 8.3, Git bundle deployment, immutable releases, atomic activation and rollback | Repository connectors, push-to-deploy, build hooks, environment secrets, deployment logs and additional runtimes |
| Forge background work and operations | Site-scoped PHP timers, MySQL schemas, local backups and restored copies | Supervised queue workers, scheduled off-host backups, restore verification and alerts |
| Domains and HTTPS | Public HTTPS for the operator dashboard, verified TLS to the guest, private site previews, inventory of source aliases | Public ingress, aliases, redirects and ACME automation for hosted customer sites |
| Selected cPanel and Plesk experiences | Domain directory, per-site overview, grouped hosting, releases, jobs and backups | Delegated account access and clearer per-site resource and log views |
| Parachute migration | Three inventory adapters, per-site checklists, portable packages and private restore | Source-assisted file and database export, runtime and job discovery, final-delta reconciliation and cutover verification |

Forge's site and deployment workflows define the operational baseline. cPanel's Domains interface and Plesk's Websites & Domains organize everyday tasks around each site. [Forge documentation](https://laravel.com/forge/docs) · [Forge deployments](https://laravel.com/forge/docs/sites/deployments) · [cPanel Domains](https://docs.cpanel.net/cpanel/domains/domains/) · [Plesk website management](https://docs.plesk.com/en-US/obsidian/administrator-guide/website-management.70741/)

## Verification

For local tests, install PHP 8.3+, Composer, and Python 3.10+ with SQLite. Run `composer install`, `python3 -m unittest panel.tests`, and `python3 -m unittest discover -s tests`. The HTTP tests boot a real Laravel process with temporary storage and a synthetic operator database. They exercise sign-in, password upgrade, role enforcement, rate limiting, CSRF, inventory import, export and logout.

On an installed private guest, `sudo python3 examples/rehearse.py` creates synthetic `.test` sites. It exercises the signed-in panel, a PHP/MySQL invoice workflow, two Git commits, session-preserving rollback, a site-user timer, private TLS rotation, a separate backup restore and a portable Parachute package import. The receipt is saved at `/var/lib/parallax-cp-host/rehearsals/invoice.pcp.test/result.json`.
