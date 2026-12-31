# PCP — Parallax Control Panel

PCP is a free, open-source hosting control panel for infrastructure you administer. The current checkout includes the Laravel operator dashboard, Parachute inventory review and an Aperture route planner. The [native host setup](docs/APERTURE_INTEGRATION.md#install-a-dedicated-native-host) installs a loopback gateway and local operator service for preconfigured sites. The [Ubuntu 24.04 pilot](docs/LEGACY_PILOT.md) has its own Nginx-based installer. The [account gateway migration](docs/ACCOUNT_GATEWAYS.md) replaces nginx on an existing pilot with dedicated Aperture account gateways and isolated site workers for static files and PHP-FPM. The pinned Cipi projects are source references. Do not use their installers to install PCP.

## Build a site in Infinity

**Infinity Builder** runs inside the operator dashboard. **Fellowship** is the church edition. Open a project from Infinity Builder, the Sites directory or a matching Parachute review. The editor shares drafts, private media and versions with the builder installation. [Connect an Infinity workspace](docs/INFINITY.md).

## Navigate the workspace

Start in **Sites**. Select a domain for hosting and public DNS, or use the arrow beside it to open its public HTTPS address in a separate tab. That address follows public DNS and may still lead to the original host during a migration. Private preview listeners stay on loopback. Builder-only projects open their authenticated draft preview.

Operators can [prepare hosting and automate HTTPS](docs/SITE-LAUNCH.md) from **Sites → Add site**. A paired proxy verifies every domain and the active release before publishing.

Open **Sites → Deployments** to [review a GitHub commit, deploy it and configure automatic rollback](docs/DEPLOYMENTS.md). Operators can opt into automatic deployments after a manual deployment passes its health check. Assigned clients can review deployment history and activate installed releases.

In **Clients**, assign several sites to one account. Each hosting assignment includes all the domains attached to that site. Builder access is separate. Under **Sites → Domains**, operators can link names, choose **Make primary** to change the site listing and public preview, and check each name independently. The original hosting name stays attached to the site and its releases. These edits leave DNS, certificates and web routing unchanged.

**Destination** compares public A and AAAA records with the expected server and checks HTTPS. On a shared IP, set a homepage title or a redirect in **Sites → Settings** to detect the wrong site. Select the refresh icon to recheck, or open **Overview** for the expected and observed results. [Set up the cloud directory and site checks](docs/DESTINATIONS.md).

Operators can use **Servers** for the node directory and Aperture plans, **Migrations** for Parachute, **Clients** for access and **Email** for HEDWIG. Clients get their own account and assigned sites. Infinity Builder appears when the signed-in account has access. Available hosting tabs depend on the site and account.

## Connect an AI assistant

Open **MCP connections** to share selected sites and tools through the installation’s branded `/mcp` endpoint. [OAuth](docs/MCP-OAUTH.md) provides temporary read access. Operators can check [fleet reports](docs/FLEET.md), set account allowances and review [change requests](docs/MCP-OPERATIONS.md). A [Slipstream worker](docs/SLIPSTREAM-WORKER.md) can check a Linux host over SSH even if the provider has no panel integration. See [connection setup](docs/MCP.md) and [building a portable release](docs/RELEASES.md).

## Set up a branded hosting business

Open **Branding** to [customize the panel](docs/BRANDING.md). **Branding → Startup kits** includes separate launch checklists for a web hosting company and a software agency that also provides hosting. Each operator can track their own progress through both kits. The checklists link to the relevant tools and never provision sites or publish changes automatically.

## Archive or delete a site

Operators can open a domain in **Sites** and choose **Settings → Archive site**. Find it again under **Sites → Archived** by domain or alias. Archiving pauses client hosting access and hides the site from the main directory. **Restore** brings back the entry and any remaining assignments.

To remove an archived entry permanently, select **Delete…**, type the original hosting name shown in the confirmation and choose **Delete from PCP**. This deletes its directory settings and client hosting assignments. PCP remembers the domain to keep host discovery from recreating the entry. **Add site** can reconnect the domain later with fresh settings.

Both actions leave the running website, jobs, files, databases, backups, DNS, import history and Infinity projects alone. Archiving in Sites is separate from creating a Parachute backup. Apply the database migrations before serving an upgraded panel.

## Move a cPanel website

On the Ubuntu hosting pilot, `parallax-cp import-cpanel` restores website files, uploads and a MySQL database to a fresh private HTTPS site. It accepts a live SSH account or a cPanel full-account backup. For a standard WordPress installation it reads the database name from the site configuration, connects the restored site to its own database and updates embedded URLs. [Install and run a transfer](docs/CPANEL_TRANSFERS.md)

## Manage site files

On the Ubuntu pilot, open a prepared site and select **File manager**. Browse and edit website files, upload assets and publish changes as a new release. File access is a separate client permission. [File management and rollback](docs/FILE_MANAGER.md)

The [PCP and cPanel/WHM comparison](docs/PCP_VS_CPANEL_WHM.md) records the December 16 pilot and its earlier packaged build. See [HEDWIG](docs/HEDWIG.md) for the mail dashboard and [transactional email](docs/TRANSACTIONAL_EMAIL.md) for the proposed service for applications using NEXUS.

## Get the source

```sh
git clone --recurse-submodules https://github.com/Parallax-Web-Services/pcp.git
cd pcp
python3 tools/check-upstreams.py
```

In an existing checkout, run `git submodule update --init --recursive` to populate or align the four pinned source directories. The lock file records Aperture and the three Cipi repositories. [Pinned sources](upstreams.lock.json)

## Plan a route

```sh
php bin/pcp profiles
php bin/pcp plan laravel-php shop shop.example.test /run/pcp/shop/app.sock
php bin/pcp plan static landing landing.example.test 127.0.0.1:19001
php tests/plan.php
```

In the dashboard, sign in and select **Aperture plan**. Both entry points generate a backend fragment and the literal arguments for Aperture's park and bind commands. Apply the fragment to the gateway's operator-owned pool, prepare an isolated worker and use the running gateway's registry and readiness checks before binding.

With the native host agent connected, operators can activate preconfigured routes from **Sites**, including sites reviewed and added from Parachute. [Connect the local dashboard](docs/APERTURE_INTEGRATION.md#connect-the-local-dashboard)

WordPress (WP Hyperdrive) and Magento (Lambogento) show their qualification requirements until native PHP routing, persistent state and restore are verified. [Native integration and test setup](docs/APERTURE_INTEGRATION.md)

## Run the dashboard locally

Use PHP 8.3+ with PDO SQLite and ZIP, Composer, and Python 3.10+ with SQLite. Run these commands from the source checkout. The operator password prints once and the server listens on loopback.

```sh
composer install
pcp_demo="$(mktemp -d)"
export DB_DATABASE="$pcp_demo/panel.sqlite3"
export LARAVEL_STORAGE_PATH="$pcp_demo/storage"
export PCP_HOST_RECEIPTS="$pcp_demo/receipts" PCP_OPS_SOCKET="$pcp_demo/ops.sock"
export APP_ENV=local APP_DEBUG=false
export APP_KEY="base64:$(openssl rand -base64 32)"
mkdir -p "$LARAVEL_STORAGE_PATH"/framework/{cache/data,views,sessions} "$LARAVEL_STORAGE_PATH"/logs
touch "$DB_DATABASE"
php artisan migrate --force
pcp_password="$(openssl rand -hex 24)"
printf '%s\n' "$pcp_password" | php artisan pcp:bootstrap-operator
printf 'Operator password for operator: %s\n' "$pcp_password"
unset pcp_password
php -S 127.0.0.1:8740 -t public bin/dashboard-router.php
```

Open `http://127.0.0.1:8740` and use the `operator` account. The [engineering baseline](docs/ENGINEERING_BASELINE.md) defines the single-host release gates. The [Cipi audit](docs/CIPI_INTEGRATION.md) records the source reuse and upstream installer dependencies.

## Platform

- **PCP:** management of sites, Git releases, databases, runtimes, workers, certificates, backups and logs.
- **Aperture:** routing, TLS and application serving. No Apache or Nginx prerequisite in the target PCP stack.
- **Parachute:** inventory, migration and verification.
- **Nebula / Nucleus:** infrastructure identity, placement and execution.
- **WP Hyperdrive:** WordPress hosting/distribution profile.
- **Lambogento:** Magento hosting/distribution profile.

The CMS profiles share the same lifecycle and control panel. They are blocked until their native origins and stateful application workflows are qualified. The existing Aperture CMS demos use internal Apache origins and are not evidence of native PHP hosting parity.

See [engineering baseline](docs/ENGINEERING_BASELINE.md), [integration notes](docs/CIPI_INTEGRATION.md) and [pinned sources](upstreams.lock.json).
