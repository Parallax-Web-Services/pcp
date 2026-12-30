# PCP — Parallax Control Panel

A free, open-source hosting control panel built around a Laravel control surface, Cipi's reusable deployment and server-management workflows, and Aperture as the intended public web server.

**Status:** integration foundation, not an installable hosting release. The pinned upstream Cipi projects are available as source references. Their installers use Nginx and must not be run as a PCP installer.

## Build a site in Infinity

**Infinity Builder** runs inside the operator dashboard. **Fellowship** is the church edition. Open a project from Infinity Builder, the Sites directory or a matching Parachute review. The editor shares drafts, private media and versions with the builder installation. [Connect an Infinity workspace](docs/INFINITY.md).

## Navigate the workspace

Start in **Sites**. Select a domain for hosting and public DNS, or use the arrow beside it to open its public HTTPS address in a separate tab. That address follows public DNS and may still lead to the original host during a migration. Private preview listeners stay on loopback. Builder-only projects open their authenticated draft preview.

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

## Get the source

```sh
git clone --recurse-submodules https://github.com/Parallax-Web-Services/pcp.git
cd pcp
git submodule status
php bin/pcp profiles
php bin/pcp plan laravel-php shop shop.example.test /run/pcp/shop/app.sock
php tests/plan.php
```

The read-only CLI emits an Aperture backend fragment and native park/bind command argument arrays. It does not deploy anything, configure DNS, install packages, or modify an existing web server. Use the same registry and readiness checks as the running Aperture gateway.

## Platform

- **PCP:** management of sites, Git releases, databases, runtimes, workers, certificates, backups and logs.
- **Aperture:** routing, TLS and application serving. No Apache or Nginx prerequisite in the target PCP stack.
- **Parachute:** inventory, migration and verification.
- **Nebula / Nucleus:** infrastructure identity, placement and execution.
- **WP Hyperdrive:** WordPress hosting/distribution profile.
- **Lambogento:** Magento hosting/distribution profile.

The CMS profiles share the same lifecycle and control panel. They are blocked until their native origins and stateful application workflows are qualified. The existing Aperture CMS demos use internal Apache origins and are not evidence of native PHP hosting parity.

See [engineering baseline](docs/ENGINEERING_BASELINE.md), [integration notes](docs/CIPI_INTEGRATION.md) and [pinned sources](upstreams.lock.json).
