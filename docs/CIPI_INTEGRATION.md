# Cipi integration

The Cipi core, API and GUI are pinned at the revisions in `upstreams.lock.json`. PCP uses submodules to reference these original projects for source review. Preserve upstream author attribution, notices and dependency licenses when incorporating code.

Cipi core includes a standalone MIT license (Copyright 2026 Andrea Pollastri). The API and GUI declare MIT in both Composer metadata and README; no standalone license file was found at their selected revisions. Retain those declarations, establish notices during the import audit, and do not assume all dependencies or bundled assets are MIT.

## Port rather than rewrite

- Reuse deployment recipes, application records, scoped users, database lifecycle, job tracking, backups and framework presets where the audit permits.
- Use the existing PCP Laravel dashboard for the first Aperture slice. Evaluate Cipi's Laravel/Livewire GUI and REST API against the existing operator permissions and lifecycle contract before importing packages.
- The current Cipi code is coupled to Nginx in `setup.sh`, `lib/app.sh`, `lib/nginx.sh`, `lib/ssl.sh`, routing, cache, health/logs, deployment and upgrade paths. Replace these call sites with typed web-serving operations. Do not emulate successful Nginx commands or silently skip unsupported behavior.
- Preserve the existing Aperture native virtual-host CLI, isolated worker profiles and Certbot lineage model. Use park, prepare, verify, bind. Do not create another serving engine.
- Disable upstream installation, automatic upstream self-updates and privileged remote operations in the PCP distribution until the replacement paths are audited and tested. No stock Cipi installer against an existing PCP/production machine.

## Profiles

The catalog in `config/hosting-profiles.json` identifies the common release lifecycle. PHP, Go, Rust and static route fragments are generated against Aperture's documented native origin interfaces; this does not qualify provisioning or application state. WP Hyperdrive and Lambogento remain blocked until native WordPress/Magento PHP routing, persistence, isolation and real backup/restore are demonstrated. The existing Aperture demos prove gateway routing using Apache origins, not an Apache-free deployment.

## Evidence

- [Cipi core](https://github.com/cipi-sh/cipi/tree/b0807fd8df9a7542e3a377735b153874a3e2931e)
- [Cipi API](https://github.com/cipi-sh/api/tree/ea5fdc09e2c45b3eb5fb66a71545cf1cf01477fa)
- [Cipi GUI](https://github.com/cipi-sh/gui/tree/e70ce7a9ad3f9570f1842b23abd9b1bbacc580fa)
- [Aperture virtual hosts](https://github.com/Parallax-Web-Services/aperture/blob/master/docs/virtual-hosts.md)
- [Aperture PHP](https://github.com/Parallax-Web-Services/aperture/blob/master/docs/php-fpm.md)
- [Aperture CMS demos and limits](https://github.com/Parallax-Web-Services/aperture/blob/master/docs/wordpress-magento.md)
