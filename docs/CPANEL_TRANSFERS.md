# Move a cPanel website to PCP

Run the transfer on a dedicated Ubuntu 24.04 destination. The source can be a live SSH account or a full-account archive downloaded from cPanel. The destination runs Nginx, PHP 8.3 and MySQL. It serves the restored site on loopback HTTPS port 8443 so you can sign in and check the content before changing public traffic. The web files come directly from the source document root.

## Run a transfer in PCP

Open **Parachute imports** and choose **From a live account** or **Upload a full-account backup**. PCP generates a private hostname or accepts a fresh hostname you enter. An SSH account accepts a password or an unencrypted SSH key and the source host's verified SHA-256 fingerprint. PCP reads literal WordPress database credentials for the dump. Other applications use the source account’s MySQL client settings. For a backup, select the local cPanel tarball. The browser uploads it in 2 MiB chunks. The host captures the files and database, restores the site and checks its private HTTPS response. Follow **Transfer activity** to see the result and open the site.

In a server review, choose Migrate, Archive or Skip once for each site. **Save and continue** advances to the next undecided site. **Refresh DNS** updates the current site in place. **Run saved choices** queues only the saved Migrate and Archive decisions. An archive stays in the private vault.

To connect a cPanel server for unattended inventory-based operations, run the pairing tool once from a workstation with existing administrative SSH access to both hosts:

```sh
python3 tools/pair-cpanel.py old-host.example.org --source old-host --destination new-host
```

The tool verifies the source host key through the existing SSH connection. The dedicated private key stays on the PCP destination. Its authorized command on the source accepts only inventory, website file capture and cPanel-owned database dumps. Use repeatable `--site www.example.org` to limit the key to specified sites. For a multi-database account, pair all of its sites to authorize account-owned schema selection. Removing the dedicated `pcp-source-SERVER` key from the source revokes that connection.

## Install the destination

From the PCP source or the unpacked hosting distribution, run the installer on the dedicated guest. The WordPress option installs PHP's GD extension for image uploads and the checksum-pinned WP-CLI used to update URLs in serialized database records.

```sh
sudo bash ops/install.sh --wordpress
```

## Transfer from a live account

Configure SSH for the destination operator running the command. Verify the source host key and use a source account with read access to the website. The source needs `tar` and, for database-backed sites, `mysqldump` or `mariadb-dump`. The dump runs as that SSH account and reads its MySQL client settings. A site-scoped MySQL client options file on the source can be selected with `--mysql-defaults /absolute/path/to/client.cnf`.

```sh
sudo parallax-cp import-cpanel preview.example.test \
  --ssh account@old-host.example.org --source-domain www.example.org
```

The transfer reads `public_html` relative to the source account's home and streams the database directly to the destination. Use `--document-root sites/shop` for another document root under that account. Coordinate a quiet write window for a consistent copy across the SQL snapshot and uploaded files. Each transfer captures one point in time.

When the workstation holds access to both servers, run the relay there. It needs Python 3.10+, OpenSSH, PHP CLI for WordPress, and private temporary disk space for the captured and packaged site. It streams the verified package to the destination over SSH and removes its temporary files on exit. The destination SSH operator must be able to invoke the installed `parallax-cp` receiver with noninteractive sudo.

```sh
python3 tools/parachute-transfer.py new-host preview.example.test \
  --ssh old-host --source-account account --source-domain www.example.org
```

`--source-account` is for a cPanel administrative SSH login. Files are read as the selected Unix account. Before dumping its database, PCP verifies the schema against that account's cPanel database ownership record. The source and destination can use separate keys configured in OpenSSH. EasyApache's generated `.ea-php-cli.cache` version symlinks are omitted from the PHP 8.3 destination.

## Review sites on a cPanel server

The administrative collector reads cPanel's account and virtual-host metadata, including each document root, assigned IP, website aliases and account database names. Run it from your operations workstation. The following commands use the example SSH aliases `old-host` and `new-host`.

```sh
umask 077
ssh old-host '/usr/local/cpanel/3rdparty/bin/perl - old-host.example.org' < tools/cpanel-inventory.pl > inventory.json
python3 tools/parachute-manifest.py parachute inventory.json --check-dns --output review.json
```

In **Parachute imports**, upload `review.json` as a **Parachute hosting manifest**. The review compares Google and Cloudflare’s A and AAAA answers with the source IPs. When a resolver returns no A address, PCP also requests NS records. If recursive NS lookups are inconclusive, PCP uses `dig` to find the delegation in the parent zone. Nameservers identify who serves DNS. Only web addresses count toward an origin match, and a proxy can conceal the origin. Expand **DNS details** for individual hostnames, CNAMEs, resolver results and TTLs. **Refresh DNS** updates the current site in place.

Choose **Migrate**, **Skip** or **Archive**, then **Save and continue**. Archive keeps the original files and selected database dumps in the private vault. PCP reads the database name from a conventional WordPress configuration. Archives can also detect local MySQL databases from Laravel’s application-root `.env` or Magento 1’s `app/etc/local.xml` when the schema is mapped to the cPanel account. For other configurations, choose the databases or select **Site uses no database**. Multiple schemas can be archived. Each dump includes the whole selected schema, including data shared with other sites.

Download the saved manifest and the transfer and archive tools from the review. Extract the tools on the workstation with SSH access to both hosts. The same commands are included in the hosting distribution. A final run checks the current source ownership and directory boundaries and excludes separately inventoried nested sites. Public traffic is switched separately by the operator.

```sh
python3 tools/parachute-batch.py parachute-pcp-migration.json
python3 tools/parachute-batch.py parachute-pcp-migration.json --ssh old-host --destination new-host --site www.example.org --execute
```

The archive receipt contains its path and SHA-256. The private vault is `/var/lib/parallax-cp-host/archives/DOMAIN/SHA256.tar.gz`. The tarball contains the original files under `homedir`, the selected schemas under `mysql` and a `parachute-site.json` inventory recording their locations. For a conventional single-site WordPress archive, supply the tarball to `import-cpanel --backup` on a fresh hostname. For an app with a custom directory or multiple databases, use the recorded paths and restore the listed schemas into the appropriate application runtime.

## Restore from a cPanel backup

Copy the full-account tarball to private storage on the destination and supply a fresh hostname.

```sh
sudo parallax-cp import-cpanel restored.example.test --backup /private/account.tar.gz
```

PCP reads the selected tree under `homedir` and the named schema under `mysql`. It accepts archives with an enclosing account directory or those sections at the top level. It reads the primary domain from the account metadata. Supply `--source-domain` when the archive omits it or when selecting a custom document root. [cPanel backup contents](https://docs.cpanel.net/knowledge-base/backup/backup-tarball-contents/)

## Check the restored site

The command prints the original domain, destination release, HTTPS URL and observed HTTP status. The restored site appears in the operator dashboard under **Sites**. From the destination, check the response using the private preview CA.

```sh
curl --cacert /var/lib/parallax-cp-host/preview-ca.crt \
  --resolve preview.example.test:8443:127.0.0.1 https://preview.example.test:8443/
```

Sign in with a migrated application account, open a post and an attachment, and verify an edit. To view the site from a workstation, forward local port 8443 over SSH, resolve the preview name to loopback, and trust the guest's public preview CA for that test.

In private WordPress previews, browser requests for page resources stay on the preview origin. WordPress cron and email delivery through `wp_mail` are paused. Jetpack uses staging mode and serves media from the site's own uploads. Externally hosted widgets and third-party integrations need a separate check during cutover. [Jetpack module overrides](https://developer.jetpack.com/docs/customization/module-overrides/)

The destination keeps the captured package in root-only storage while restoring. If restoration is interrupted, resume from that capture. After a successful HTTPS check, PCP releases the temporary copy.

```sh
sudo parallax-cp import-cpanel preview.example.test --resume
sudo parallax-cp backup preview.example.test
sudo parallax-cp restore-copy preview.example.test SNAPSHOT_ID recovery.example.test
```

## Put a verified site on its public hostname

For the final capture, pause writers and scheduled jobs on the source. Use the site's real hostname as the fresh destination and add `--public-https`. This selects `https://HOSTNAME` for WordPress links and preserves the site's configured cron setting. The same option works with an account backup.

```sh
sudo parallax-cp import-cpanel www.example.org \
  --ssh account@old-host.example.org --source-domain www.example.org --public-https
```

Point your existing HTTPS ingress at the site's private listener. For an Nginx frontend on the dedicated destination, place these directives in the existing TLS virtual host for the public name. The frontend supplies its public certificate and renewal policy.

```nginx
location / {
    proxy_set_header Host www.example.org;
    proxy_ssl_server_name on;
    proxy_ssl_name www.example.org;
    proxy_ssl_trusted_certificate /var/lib/parallax-cp-host/preview-ca.crt;
    proxy_ssl_verify on;
    proxy_pass https://127.0.0.1:8443;
}
```

Verify the frontend with the public hostname directed to the new address before switching traffic. Keep the old site available for rollback and reconcile any writes accepted after switching. Restoring a backup to a new hostname creates a private recovery copy.

## Supported sites

- **WordPress** supports a single installation at the root of its domain, a conventional `wp-config.php`, a literal database name and table prefix, and the normal `wp-content/uploads` tree. The transfer preserves posts, users, themes, plugins and media. Restored uploads are writable across releases. WP-CLI rewrites registered site origins in the destination database, including serialized values, and preserves post GUIDs. Scheduled WordPress tasks stay paused on the private preview. Multisite, custom content directories and external media stores need separate migration work.
- **Other PHP sites** can select a single schema with `--database account_shop`, or use `--files-only` for a file-backed application. The destination PHP pool supplies `PCP_DB_NAME`, `PCP_DB_USER`, `PCP_DB_SOCKET` and `PCP_UPLOADS`. Applications with custom connection or writable-directory settings need to use the destination settings. Static sites with an `index.html` can transfer directly.
- The transfer accepts regular website files and directories. It leaves source-side mail, account grants, scheduled jobs and authoritative DNS in place. Review custom Apache access and rewrite rules, runtime dependencies and any plugin integrations before enabling public ingress. Public DNS cutover and final write reconciliation are operator actions.
