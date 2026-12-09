# PCP — Parallax Control Panel

A free, open-source hosting control panel built around a Laravel control surface, Cipi's reusable deployment and server-management workflows, and Aperture as the intended public web server.

**Status:** integration foundation, not an installable hosting release. The pinned upstream Cipi projects are available as source references. Their installers use Nginx and must not be run as a PCP installer.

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
