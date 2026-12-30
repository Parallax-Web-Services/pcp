# PCP — Parallax Control Panel

PCP is a hosting control panel for infrastructure you administer. The current checkout includes the Laravel operator dashboard, Parachute inventory review and an Aperture route planner. The [native host setup](docs/APERTURE_INTEGRATION.md#install-a-dedicated-native-host) installs a loopback gateway and local operator service for preconfigured sites. The [Ubuntu 24.04 pilot](docs/LEGACY_PILOT.md) has its own Nginx-based installer.

## Build a site in Infinity

**Infinity Builder** runs inside the operator dashboard. **Fellowship** is the church edition. Open a project from Infinity Builder, the Sites directory or a matching Parachute review. The editor shares drafts, private media and versions with the builder installation. [Connect an Infinity workspace](docs/INFINITY.md).

## Move a cPanel website

On the Ubuntu hosting pilot, `parallax-cp import-cpanel` restores website files, uploads and a MySQL database to a fresh private HTTPS site. It accepts a live SSH account or a cPanel full-account backup. For a standard WordPress installation it reads the database name from the site configuration, connects the restored site to its own database and updates embedded URLs. [Install and run a transfer](docs/CPANEL_TRANSFERS.md)

## Manage site files

On the Ubuntu pilot, open a prepared site and select **File manager**. Browse and edit website files, upload assets and publish changes as a new release. File access is a separate client permission. [File management and rollback](docs/FILE_MANAGER.md)

The [PCP and cPanel/WHM comparison](docs/PCP_VS_CPANEL_WHM.md) covers the current working tree and the packaged build. [HEDWIG by Parallax](docs/TRANSACTIONAL_EMAIL.md) is the proposed transactional email service for applications using NEXUS.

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
