# PCP vs cPanel & WHM

**16 December 2026** · Parallax Control Panel · 55 workflows · [Filterable Excel workbook](PCP_VS_CPANEL_WHM.xlsx)

**PCP is a good fit for reviewing cPanel sites, rehearsing individual website moves and delegating publishing. Keep cPanel/WHM or equivalent services for full shared-hosting accounts.**

A full cPanel backup is an input to PCP’s website importer. The pilot restores a selected web tree and at most one MySQL schema per migration. Mail, account grants, source cron jobs and authoritative DNS stay behind. See the [PCP transfer scope](CPANEL_TRANSFERS.md#supported-sites) and [WHM Transfer Tool](https://docs.cpanel.net/whm/transfers/transfer-tool/).

The comparison includes local work beyond `6608063`. The [14 December package](#build-differences) has an older staff-only dashboard. Several host tools exist only in the working tree.

## Where PCP fits

| Use case | Recommendation | What to verify |
| --- | --- | --- |
| Review a portfolio | Use PCP | Import the inventory, inspect public DNS and record a decision for each site. Keep archives separate from sites selected for migration. |
| Move a website | Pilot first | Start with a static site, a compatible PHP site or a conventional single-site WordPress install. Verify a private copy, uploads, application writes and recovery before cutover. |
| Delegate publishing | Use with setup | Assign hosting and Infinity projects independently. Verify the installed builder and public renderer before giving clients publishing access. |
| Run stateful apps on Aperture | Defer | Verify durable uploads and database state after restart, then restore to a separate destination while an unrelated site stays online. |
| Replace shared hosting | Defer | Keep external DNS and mail. Pilot application delivery separately. Packages and quotas can wait until shared hosting is in scope. |

## How to read the matrix

PCP ratings describe the inspected code path. Each row covers a different task, so the counts do not measure percentage parity or production readiness. A dash marks a task handled elsewhere or a comparison without a close match.

The cPanel and WHM columns describe documented capabilities. Availability varies by version, server role, installed components, license, feature list and account permissions. Manage Team and WP Toolkit Deluxe have additional restrictions. [cPanel interface](https://docs.cpanel.net/cpanel/the-cpanel-interface/the-cpanel-interface/) · [Manage Team](https://docs.cpanel.net/cpanel/preferences/manage-team/) · [WP Toolkit editions](https://docs.cpanel.net/knowledge-base/cpanel-developed-plugins/wp-toolkit/)

| PCP status | Rows | Meaning |
| --- | --- | --- |
| Implemented | 15 | The named workflow exists on the indicated path. Setup may be required. |
| Limited | 16 | PCP covers part of the workflow or supports a narrower set of inputs. |
| External | 5 | The operator or another service performs this task outside PCP. |
| Gap | 16 | No corresponding PCP control or command was found in this scan. |
| Plan only | 1 | PCP generates configuration without provisioning the application. |
| Blocked | 2 | The native profile or its acceptance criteria still have unmet requirements. |

| PCP path | Scope |
| --- | --- |
| [Dashboard](../routes/web.php) | Laravel catalog, sign-in, permissions and Parachute review. Staff and clients have different controls. |
| [Pilot](../docs/LEGACY_PILOT.md) | Dedicated Ubuntu 24.04 host with Nginx, PHP 8.3 and MySQL. Some tasks require the administrator CLI. |
| [Native](../docs/APERTURE_INTEGRATION.md) | Aperture gateway with operator-prepared workers. Enabling the native socket replaces the pilot site controls and disables dashboard transfers. |
| [Infinity](../docs/INFINITY.md) | Optional builder using a separately installed Fellowship checkout, one configured workspace and an external public renderer. |
| [Both](../app/Http/Controllers/SiteController.php) | An observation about both hosting paths. They are alternative configurations. |

Feature names link to a relevant PCP file. For gaps, these files show the scope of the controls reviewed. The cPanel and WHM entries link to the corresponding vendor documentation. The [engineering baseline](ENGINEERING_BASELINE.md) and [Cipi references](CIPI_INTEGRATION.md) describe goals or upstream components and do not establish shipped support.

## Migration

| Feature | PCP status | PCP scope and limits | cPanel · account user | WHM · administrator |
| --- | --- | --- | --- | --- |
| [Inventory and checklists](../app/Http/Controllers/ImportController.php) | **Implemented** · Dashboard | Parachute imports WHM, cPanel, Forge and Plesk inventories. Save checks and export a manifest. Adding sites creates catalog entries only. | [View the domains on one account](https://docs.cpanel.net/cpanel/domains/domains/). | [Transfer Tool lists remote accounts and packages. Plesk transfers have limits](https://docs.cpanel.net/whm/transfers/transfer-tool/). |
| [Site-by-site decisions](../app/Models/ImportBatch.php) | **Implemented** · Dashboard | For a cPanel server inventory, choose Migrate, Archive or Skip per site. Only migrations enter the catalog when applied. | — | [Select accounts and server settings to transfer](https://docs.cpanel.net/whm/transfers/transfer-tool/). |
| [DNS checks before moving](../panel/dns_review.py) | **Implemented** · Dashboard | Compare public A and AAAA answers with source IPs. Inspect aliases, TTLs and delegation. A proxy can hide the origin. | [Zone Editor shows the hosted records](https://docs.cpanel.net/cpanel/domains/zone-editor/). | [DNS Zone Manager edits the hosted zone](https://docs.cpanel.net/whm/dns-functions/dns-zone-manager/). |
| [Live website capture](../host/cpanel.py) | **Limited** · Pilot | Read a document root over SSH directly, through a relay or from a paired host. Copy files alone or include one MySQL schema per migration. | [The account owner can supply a backup](https://docs.cpanel.net/cpanel/files/backup-for-cpanel/). | [Transfer Tool can copy multiple accounts, packages and configurations](https://docs.cpanel.net/whm/transfers/transfer-tool/). |
| [Full-account backup input](../app/Http/Controllers/TransferController.php) | **Limited** · Pilot | Read a cPanel tarball by CLI or chunked browser upload. Restore the selected web tree and optional schema to a fresh hostname. | [Generate and download a full backup](https://docs.cpanel.net/cpanel/files/backup-for-cpanel/). | [Restore an account archive or cpmove file](https://docs.cpanel.net/whm/transfers/transfer-or-restore-a-cpanel-account/). |
| [Batch transfers and retries](../host/transfer_worker.py) | **Implemented** · Pilot | Queue saved choices on a paired server. Track progress, retry retained captures and check the private HTTPS response. Native mode disables these actions. | — | [Review pending and completed transfer or restore sessions and logs](https://docs.cpanel.net/whm/transfers/review-transfers-and-restores/). |
| [Archive without deploying](../host/sitearchive.py) | **Implemented** · Pilot | Store selected site files and multiple owned schemas in a private vault with a SHA-256 receipt. Multi-schema recovery needs manual work. | [Full and partial backup downloads](https://docs.cpanel.net/cpanel/files/backup-for-cpanel/). | [Choose accounts and destinations for backups](https://docs.cpanel.net/whm/backup/backup-configuration/). |
| [Whole-account migration](../docs/CPANEL_TRANSFERS.md) | **Gap** · Both | Website transfer leaves source mail, account permissions, cron jobs and authoritative DNS in place. Archive input does not recreate a hosting account. | [Account archives can include mail, DNS and cron data](https://docs.cpanel.net/knowledge-base/backup/backup-tarball-contents/). | [Transfer accounts with supported settings and data, subject to transfer options](https://docs.cpanel.net/whm/transfers/transfer-tool/). |
| [Traffic cutover](../docs/CPANEL_TRANSFERS.md) | **External** · Both | Pause writes, reconcile changes, connect the public frontend and switch DNS separately. No continuous synchronization. | [Edit records if this service hosts the zone](https://docs.cpanel.net/cpanel/domains/zone-editor/). | [Live Transfer between cPanel servers can proxy traffic and recopy mail. External DNS still needs coordination](https://docs.cpanel.net/whm/transfers/transfer-tool/). |

## Accounts and delegation

| Feature | PCP status | PCP scope and limits | cPanel · account user | WHM · administrator |
| --- | --- | --- | --- | --- |
| [Client sign-in and reset](../app/Http/Controllers/ClientController.php) | **Implemented** · Dashboard | Staff create logins with a 48-hour setup password. Clients choose a password. Resetting a password or disabling access revokes existing sessions. | [Account and team users can change passwords](https://docs.cpanel.net/cpanel/preferences/password-and-security/). | [Create accounts, reset passwords and require changes](https://docs.cpanel.net/whm/account-functions/). |
| [Delegated access](../app/Http/Middleware/AssignedSite.php) | **Implemented** · Dashboard | Assign hosting domains and Infinity projects separately. Clients can act only on assigned resources. Staff retain imports and account management. | [Manage Team offers roles and services on eligible licenses](https://docs.cpanel.net/cpanel/preferences/manage-team/). | [Assign feature lists to packages](https://docs.cpanel.net/whm/packages/feature-manager/). |
| [Hosting account lifecycle](../routes/web.php) | **Limited** · Both | A disabled login leaves the site running. No general action to suspend service, terminate a hosting account or remove its resources. | [Manage domains inside an account](https://docs.cpanel.net/cpanel/domains/domains/). | [Create, modify, suspend or terminate hosting accounts](https://docs.cpanel.net/whm/account-functions/). |
| [Reseller administration](../routes/web.php) | **Gap** · Both | No reseller ownership tier, delegated account creation or reseller resource pool. | — | [Assign reseller privileges, IPs and account ownership. Review reseller usage](https://docs.cpanel.net/whm/resellers/). |
| [Packages and feature sets](../config/hosting-profiles.json) | **Gap** · Both | Aperture profiles describe backend servers. PCP has no hosting packages or feature lists. | [Providers control which tools appear](https://docs.cpanel.net/cpanel/the-cpanel-interface/the-cpanel-interface/). | [Apply feature lists to hosting packages](https://docs.cpanel.net/whm/packages/feature-manager/). |
| [Disk and bandwidth limits](../routes/web.php) | **Gap** · Both | No per-client disk or transfer allowance, quota editor or overage report. | [Disk usage by directory](https://docs.cpanel.net/cpanel/files/). | [Set disk, bandwidth, mailbox and database limits by package](https://docs.cpanel.net/whm/packages/add-a-package/). |
| [Two-factor authentication](../app/Http/Controllers/SessionController.php) | **Gap** · Dashboard | Local passwords, login throttling and session checks exist. No second-factor enrollment or challenge found. | [Configure a second factor when enabled](https://docs.cpanel.net/cpanel/security/). | [Configure TOTP authentication for panel logins](https://docs.cpanel.net/whm/security-center/two-factor-authentication-for-whm/). |

## Domains and hosting

| Feature | PCP status | PCP scope and limits | cPanel · account user | WHM · administrator |
| --- | --- | --- | --- | --- |
| [Add a site and aliases](../app/Http/Controllers/AddSiteController.php) | **Implemented** · Dashboard | Staff can enter a domain without an import. PCP checks name conflicts and records aliases. Hosting, routing and DNS require separate steps. | [Add domains, aliases and document roots within plan limits](https://docs.cpanel.net/cpanel/domains/domains/create-a-new-domain/). | [Provision a domain with a hosting account](https://docs.cpanel.net/whm/account-functions/create-a-new-account/). |
| [Serving aliases and redirects](../app/Services/AperturePlanner.php) | **Limited** · Both | Native routes require exact configured hostnames. The pilot generates one server name per site. No general redirect editor. | [Manage web redirects](https://docs.cpanel.net/cpanel/domains/redirects/). | [Manage Apache settings and includes](https://docs.cpanel.net/whm/service-configuration/apache-configuration/). |
| [DNS zone management](../panel/dns_review.py) | **External** · Both | DNS review is read-only. Keep an authoritative DNS service for zone records, delegation and updates. | [Add, edit and delete records where enabled](https://docs.cpanel.net/cpanel/domains/zone-editor/). | [Manage zones and zone templates](https://docs.cpanel.net/whm/dns-functions/). |
| [Private website preview](../host/siteconfig.py) | **Implemented** · Pilot | Serve on loopback port 8443 with a private CA. The UI shows expiry. An administrator can renew the preview certificate by CLI. | [Temporary domains support testing before registration](https://docs.cpanel.net/cpanel/domains/domains/create-a-new-domain/). | [Temporary primary domains are available with restrictions](https://docs.cpanel.net/whm/account-functions/create-a-new-account/). |
| [Public HTTPS and renewal](../host/cpanel.py) | **External** · Both | The operator supplies public ingress and certificates. The pilot’s `--public-https` sets the application URL. Its dashboard renewal timer covers the private backend. | [Check domain certificate status](https://docs.cpanel.net/cpanel/security/ssl-tls-status/). | [AutoSSL provisions certificates for eligible domains](https://docs.cpanel.net/whm/ssl-tls/manage-autossl/). [It also attempts renewal](https://support.cpanel.net/hc/en-us/articles/1500006023822-How-often-does-AutoSSL-attempt-to-renew). |
| [Website preparation](../host/siteconfig.py) | **Implemented** · Pilot | Prepare a private site with a Unix identity, PHP 8.3 pool, MySQL schema, uploads and sessions. Choose public, `public_html` or `httpdocs`. | [Manage domains and document roots](https://docs.cpanel.net/cpanel/domains/domains/). | [Create an account with its domain and package](https://docs.cpanel.net/whm/account-functions/create-a-new-account/). |
| [Native route activation](../host/native.py) | **Implemented** · Native | Activate an allowlisted hostname after preparing its pool and worker. Aperture checks readiness and HTTP response, records the operation and supports retries. | [Manage hosted domains](https://docs.cpanel.net/cpanel/domains/domains/). | [Manage Nginx as an optional caching reverse proxy](https://docs.cpanel.net/whm/software/nginx-manager/). |
| [Static and Laravel PHP serving](../tests/aperture_preview.py) | **Limited** · Native | Local static and PHP-FPM workers served test requests. The operator supplies workers. Durable application state and full release management remain unverified. | [Application Manager uses Passenger for supported applications](https://docs.cpanel.net/cpanel/software/application-manager/). | [Configure PHP-FPM by domain or system](https://docs.cpanel.net/whm/software/multiphp-manager-for-whm/). |
| [Go and Rust application hosting](../app/Services/AperturePlanner.php) | **Plan only** · Native | The Laravel Go and Rust profiles generate loopback HTTP configuration. PCP does not build or supervise these application workers. | [Passenger supports selected runtimes. No direct equivalent claimed](https://docs.cpanel.net/cpanel/software/application-manager/). | — |
| [Native WordPress and Magento](../config/hosting-profiles.json) | **Blocked** · Native | The planner lists unmet requirements for WP Hyperdrive and Lambogento and stops before generating a route. | [WP Toolkit covers WordPress. No Magento equivalent assumed](https://docs.cpanel.net/knowledge-base/cpanel-developed-plugins/wp-toolkit/). | [Configure access to WP Toolkit](https://docs.cpanel.net/whm/plugins/wp-toolkit-for-whm/). |
| [PHP versions and tuning](../app/Http/Controllers/SiteController.php) | **Limited** · Both | The pilot checks compatibility with PHP 8.3. A native PHP plan targets an existing socket. No per-domain version selector or INI editor. | [Select installed PHP versions and pool options](https://docs.cpanel.net/cpanel/software/multiphp-manager-for-cpanel/). | [MultiPHP and EasyApache control versions, settings and components](https://docs.cpanel.net/whm/software/). |

## Publishing and developer tools

| Feature | PCP status | PCP scope and limits | cPanel · account user | WHM · administrator |
| --- | --- | --- | --- | --- |
| [Visual site builder](../docs/INFINITY.md) | **Implemented** · Infinity | An installed Fellowship workspace adds Infinity editing, private media, previews and church templates. Hosting and builder permissions are separate. | [Sitejet includes visual editing, templates and publishing](https://docs.cpanel.net/cpanel/domains/sitejet-builder/). | [Control access through feature lists where supported](https://docs.cpanel.net/whm/packages/feature-manager/). |
| [Publishing and version history](../app/Http/Controllers/InfinityController.php) | **Implemented** · Infinity | Save drafts, review or restore versions and publish a release. A separate application serves public pages. Publishing leaves host releases and DNS unchanged. | [Publish the Sitejet design to a domain](https://docs.cpanel.net/cpanel/domains/sitejet-builder/). | — |
| [WordPress migration](../docs/CPANEL_TRANSFERS.md) | **Limited** · Pilot | Move a standard single-site installation, uploads and database. WP-CLI rewrites URLs. Private previews pause WordPress cron and `wp_mail`. Multisite needs separate work. | [Manage existing WordPress installations in WP Toolkit](https://docs.cpanel.net/knowledge-base/cpanel-developed-plugins/wp-toolkit/). | [Move supported accounts with their website data](https://docs.cpanel.net/whm/transfers/transfer-tool/). |
| [WordPress maintenance](../ops/install.sh) | **Gap** · Both | No panel controls for fresh WordPress installs, plugin and theme updates or staging clones. The pilot installs WP-CLI for migration. | [WP Toolkit installs and updates sites. Staging and cloning require Deluxe](https://docs.cpanel.net/knowledge-base/cpanel-developed-plugins/wp-toolkit/). | [Administer WP Toolkit and feature access](https://docs.cpanel.net/whm/plugins/wp-toolkit-for-whm/). |
| [Git releases and rollback](../host/releases.py) | **Implemented** · Pilot | An administrator deploys a Git bundle and commit by CLI. Authorized users can switch installed releases atomically in the panel. Database changes persist. | [Push or pull deployment tasks use .cpanel.yml. Rollback depends on the deployment design](https://docs.cpanel.net/knowledge-base/web-services/guide-to-git-deployment/). | — |
| [Remote repositories and automatic deployment](../host/releases.py) | **Gap** · Both | The pilot accepts local Git bundles. Neither path offers a repository connector, push trigger or build hooks. | [Create, clone and manage repositories. Configure deployment separately](https://docs.cpanel.net/cpanel/files/git-version-control/). | — |
| [Scheduled jobs](../host/schedules.py) | **Limited** · Pilot | Run site-owned PHP scripts or Artisan commands on five preset UTC schedules. PCP checks enabled scripts before switching releases. | [Enter cron commands and schedules, with optional email output](https://docs.cpanel.net/cpanel/advanced/cron-jobs/). | [Configure selected server maintenance schedules](https://docs.cpanel.net/whm/server-configuration/configure-cpanel-cron-jobs/). |
| [File manager](../docs/FILE_MANAGER.md) | **Limited** · Pilot | Manage web root files with a separate grant. Upload, download, edit, copy, move or delete with release rollback. No shared media, hidden paths or archive extraction. | [Browse, edit, upload and organize files](https://docs.cpanel.net/cpanel/files/file-manager/). | — |
| [FTP accounts and Web Disk](../routes/web.php) | **Gap** · Both | No FTP users or WebDAV storage controls found. | [Manage FTP accounts and Web Disk where enabled](https://docs.cpanel.net/cpanel/files/). | [Configure FTP service and Web Disk settings](https://docs.cpanel.net/whm/service-configuration/). |
| [SSH access and terminal](../host/siteconfig.py) | **Gap** · Both | Pilot site users have no login shell. PCP uses SSH to read migration sources. No client shell or key manager was found. | [Manage SSH keys](https://docs.cpanel.net/cpanel/security/ssh-access/). [Open a browser terminal where enabled](https://docs.cpanel.net/cpanel/advanced/). | [Choose disabled, jailed or normal shell access](https://docs.cpanel.net/whm/account-functions/manage-shell-access/). |

## Data and recovery

| Feature | PCP status | PCP scope and limits | cPanel · account user | WHM · administrator |
| --- | --- | --- | --- | --- |
| [MySQL database provisioning](../host/siteconfig.py) | **Limited** · Pilot | One schema and local socket-authenticated user per prepared site. No panel controls for additional databases, users or grants. | [Manage MySQL or MariaDB databases, users and privileges](https://docs.cpanel.net/cpanel/databases/manage-my-databases/). | [Manage engine settings, database mappings and users](https://docs.cpanel.net/whm/database-services/). |
| [Database administration](../routes/web.php) | **Gap** · Both | Import and backup handle SQL internally. No interactive SQL console, phpMyAdmin, remote grants or PostgreSQL provisioning found. | [phpMyAdmin, remote access and optional PostgreSQL tools](https://docs.cpanel.net/cpanel/databases/). | [Manage database hosts, processes and engine configuration](https://docs.cpanel.net/whm/database-services/). |
| [Site backup](../host/releases.py) | **Implemented** · Pilot | The CLI saves code, uploads, MySQL and job definitions locally with checksums for the data files. The UI lists snapshot IDs. | [Download full or partial backups](https://docs.cpanel.net/cpanel/files/backup-for-cpanel/). | [Set server backup policy and select accounts](https://docs.cpanel.net/whm/backup/backup-configuration/). |
| [Restore and recovery](../host/releases.py) | **Limited** · Pilot | The CLI verifies checksums and restores to a fresh site identity. Jobs await review. No in-place, per-file or full-account restore control. | [Restore individual files from eligible local backups](https://docs.cpanel.net/cpanel/files/). | [Restore one or more accounts by date or account](https://docs.cpanel.net/whm/backup/backup-restoration/). |
| [Scheduled off-site backups](../host/releases.py) | **Gap** · Both | No built-in retention policy or scheduled remote destination. Operators must arrange off-host copies and recovery testing. | [Download backups or send supported backups remotely](https://docs.cpanel.net/cpanel/files/backup-for-cpanel/). | [Set frequency, retention and destinations such as S3 or rsync](https://docs.cpanel.net/whm/backup/backup-configuration/). |
| [Native persistent storage](../docs/APERTURE_INTEGRATION.md) | **Blocked** · Native | The current PHP worker uses temporary storage. Persistent uploads, scoped database access and a tested restore remain prerequisites for stateful hosting. | [Manage account-owned data and users](https://docs.cpanel.net/cpanel/databases/manage-my-databases/). | [Restore account data from configured backups](https://docs.cpanel.net/whm/backup/backup-restoration/). |

## Mail and server operations

| Feature | PCP status | PCP scope and limits | cPanel · account user | WHM · administrator |
| --- | --- | --- | --- | --- |
| [Mailboxes and webmail](../docs/TRANSACTIONAL_EMAIL.md) | **External** · Both | Keep the existing mailbox provider. HEDWIG by Parallax would deliver outbound application mail submitted through NEXUS. | [Manage email accounts and open webmail](https://docs.cpanel.net/cpanel/email/email-accounts/). | [Configure the mail server and Exim](https://docs.cpanel.net/whm/service-configuration/). |
| [Forwarding and spam controls](../routes/web.php) | **External** · Both | No local forwarders, autoresponders, filters, spam policy or mail queue UI. These stay with the mail provider. | [Configure forwarders, filters and autoresponders](https://docs.cpanel.net/cpanel/email/). [Set spam rules](https://docs.cpanel.net/cpanel/email/spam-filters/). | [Manage the queue, delivery reports and greylisting](https://docs.cpanel.net/whm/email/). |
| [Server installation and updates](../ops/install.sh) | **Limited** · Both | Separate installers target dedicated Ubuntu 24.04 hosts. The pilot installs Nginx, PHP and MySQL. Native setup expects a built Aperture binary and prepared configuration. | — | [Supported OS families include AlmaLinux, CloudLinux, Rocky Linux and Ubuntu](https://docs.cpanel.net/installation-guide/system-requirements/). [Configure update preferences](https://docs.cpanel.net/whm/server-configuration/update-preferences/). |
| [Web stack management](../host/siteconfig.py) | **Limited** · Both | The pilot writes and validates Nginx and PHP-FPM settings. Native pools and workers require operator setup. No package or module selector. | [Choose from provider-installed PHP versions](https://docs.cpanel.net/cpanel/software/multiphp-manager-for-cpanel/). | [Install and update Apache, PHP and web components with EasyApache 4](https://docs.cpanel.net/whm/software/easyapache-4-interface/). |
| [IP address administration](../panel/cpanel_review.py) | **Gap** · Both | The inventory records source addresses, with no dedicated IP pool, assignment or migration wizard. | — | [Add and allocate addresses, including IPv6, or migrate IPs](https://docs.cpanel.net/whm/ip-functions/). |
| [Traffic statistics and site logs](../resources/views/site.blade.php) | **Gap** · Both | Receipts show operations and site state. No customer access log, error log, visitor statistics or bandwidth dashboard found. | [View raw access, errors, visitors, bandwidth and statistics](https://docs.cpanel.net/cpanel/metrics/). | [Configure statistics processing](https://docs.cpanel.net/whm/server-configuration/). |
| [Service health and alerts](../host/native.py) | **Limited** · Both | Route checks and transfer probes are point-in-time observations. No general service monitor, restart console or notification rules found. | — | [Enable and monitor services](https://docs.cpanel.net/whm/service-configuration/service-manager/). [Select notification channels](https://docs.cpanel.net/whm/server-contacts/contact-manager/). |
| [Operation history and retries](../host/native.py) | **Limited** · Both | Native activations have per-user receipts and retry keys. Transfer jobs track progress and recovery. No unified audit of every panel action. | [Team audit log on eligible licenses](https://docs.cpanel.net/cpanel/preferences/manage-team/). | [Review transfer and restore activity](https://docs.cpanel.net/whm/transfers/review-transfers-and-restores/). |
| [Web application firewall](../routes/web.php) | **Gap** · Both | No panel-managed firewall rules or per-domain web application firewall switch found. | [Toggle ModSecurity for domains where enabled](https://docs.cpanel.net/cpanel/security/). | [Configure ModSecurity rules and vendors](https://docs.cpanel.net/whm/security-center/). |
| [Login protection](../app/Providers/AppServiceProvider.php) | **Limited** · Dashboard | Rate limits apply per IP and per IP plus username. No server-wide brute-force protection controls found. | [Change account passwords](https://docs.cpanel.net/cpanel/preferences/password-and-security/). | [Configure cPHulk for supported services](https://docs.cpanel.net/whm/security-center/cphulk-brute-force-protection/). |
| [Public automation API](../routes/web.php) | **Gap** · Both | Local commands and restricted Unix sockets exist. No documented customer API tokens, public provisioning API or plugin hooks found. | [UAPI exposes account operations](https://api.docs.cpanel.net/cpanel/introduction). | [WHM API 1 exposes server and account administration](https://api.docs.cpanel.net/whm/introduction). [WHM manages tokens and hooks](https://docs.cpanel.net/whm/development/). |
| [Multi-server coordination](../config/pcp.php) | **Gap** · Both | One local hosting destination per installation. Remote migration sources and bundled installers do not manage a fleet. | — | [DNS clusters share records](https://docs.cpanel.net/whm/clusters/dns-cluster/). [Configuration clustering covers selected settings](https://docs.cpanel.net/whm/clusters/configuration-cluster/). |

## Build differences

| Snapshot | What was inspected |
| --- | --- |
| Local source · 16 Dec 2026 | `master` at `6608063` plus staged, modified and untracked files. The working tree is the feature baseline. The file manager is a local addition. A clean checkout omits it, `ops/`, `host/cli.py`, `host/releases.py`, `host/schedules.py` and `host/transfer_worker.py`. |
| Remote source | `origin/master` was `8f6fb45` when checked. The three local commits add direct site entry, the signed-in Infinity release viewer and client accounts. The remote already has the studio integration and transfer routes. |
| Local package · 14 Dec 2026 | The newest archive found under `.runtime/releases` was `cpanel-2026-12-14/pcp-cpanel-ubuntu-24.04.tar.gz`. Its SHA-256 matched the local manifest. The package comparison uses its contents. |
| Embedded bundles | The local Nucleus and NEBULA archives in `internal/pcpbundle` both identify revision `c5e06e2` from 4 Dec. Their revision markers were inspected separately. |

| Feature | 16 Dec working tree | 14 Dec Ubuntu package |
| --- | --- | --- |
| [Site directory](../routes/web.php) | Add sites directly or from inventory. Validate domain and alias conflicts. | Import inventory to add sites. No direct creation form. |
| [Client access](../app/Http/Controllers/ClientController.php) | Assign sites and builder projects. Grant trusted clients separate file access on the pilot. Revoke sessions. | Staff-only dashboard. No client assignment routes or file manager. |
| [Infinity](../app/Http/Controllers/InfinityController.php) | Studio, private release viewer and assigned client publishing with a compatible external installation. | No Infinity integration in the archive. |
| [Parachute review](../app/Http/Controllers/ImportController.php) | Checklists plus per-site choices, DNS refresh and batch execution. | Checklists, inventory import and manifest export. No per-site decision or DNS refresh routes. |
| [cPanel website import](../host/cli.py) | SSH or archive by CLI and dashboard, plus paired sources, queued jobs, retries and vault archives. | SSH or archive by CLI, including resume. No transfer dashboard, queue worker or site vault. |
| [Pilot hosting](../host/releases.py) | Per-site PHP and MySQL, Git bundles, PHP jobs, preview TLS, local backup and `restore-copy`. | Includes the pilot installer and CLI. Release and scheduling modules match the working tree. |
| [Aperture](../config/hosting-profiles.json) | Plan and activate prepared routes. Native WordPress and Magento remain blocked. | Same hosting profile catalog, planner and native operations module. |

Package SHA-256 is `de1de43a5623f8eccb02c8f7f5e41cf4ba746d2c111815b237e71a19ace7e68e`.

## Verification

No production host was inspected or changed. The scan did not exercise a fresh privileged Ubuntu pilot install, a live customer migration, public DNS or certificate changes, or a full off-host recovery. cPanel and WHM were compared from official documentation.

The dashboard tests used system Python 3.10 with SQLite. The default Python lacked SQLite. The PHP preview passed with the existing Bubblewrap 0.8.0 because system 0.6.1 lacks `--size`. Both native checks used the existing local Aperture binaries.

| Snapshot | Command | Result | Coverage |
| --- | --- | --- | --- |
| Working tree | `/usr/bin/python3 -m unittest discover -s tests -v` | 36 passed | Dashboard, transfer and native route checks, plus five file manager tests for grants, containment, publishing and rollback. |
| Working tree | `python3 -m unittest panel.tests` | 5 passed | Inventory conversion, validation and portable site packaging. |
| Working tree | `php tests/plan.php` | Passed | Aperture plans and blocked profiles. |
| Working tree | `php tests/infinity.php ../fellowship` | Passed | Workspace access, drafts, aliases, version conflicts and releases against the built sibling checkout. |
| Working tree | `python3 tools/check-upstreams.py` | Passed | All four pinned submodules matched. Upstream features are excluded unless exposed by PCP. |
| Working tree | `/usr/bin/python3 tests/native_host.py --bin-dir .runtime/aperture-build/debug` | Passed | Staged native installer, static serving, caller isolation, readiness, retries, interruption recovery and installer replay. |
| Working tree | `/usr/bin/python3 tests/aperture_preview.py --bin-dir .runtime/aperture-build/debug --php-release .runtime/aperture-php-fixture --bwrap ../aperture/target/php-demo-tools/usr/bin/bwrap` | Passed | Loopback static and Laravel PHP responses, refusal before readiness and isolation of a stopped PHP worker. |
| 14 Dec archive | `sha256sum --check SHA256SUMS` | Matched | Compared against the manifest in the release directory. |
| 14 Dec archive | `php tests/plan.php` | Passed | Ran the archive’s planner test from a temporary extraction. |
| 14 Dec archive | `/usr/bin/python3 -m unittest panel.tests` | 5 passed | Ran the packaged inventory and packaging tests. |
| 14 Dec archive | `/usr/bin/python3 -m unittest discover -s tests -p test_cpanel_transfer.py` | 8 passed | Ran the packaged cPanel transfer tests against fixtures. |
