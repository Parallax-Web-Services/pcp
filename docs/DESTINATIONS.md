# Cloud nodes and site destinations

Apply the panel migrations on each PCP installation. Give each panel a unique public hostname with `PCP_PUBLIC_HOST`. Run the PHP web process and Artisan with the same environment.

## Register the cloud

Choose one PCP installation as the directory server. Under **Servers → Cloud nodes**, register that server's public hostname and the public IPv4 and IPv6 addresses on which it accepts websites. Add each peer's public hostname and addresses. Register aliases separately when needed. Addresses are intentionally set by the operator so that an accidental DNS change cannot redefine the expected answer. Keep them current when a server moves.

A hostname accepts up to eight public addresses. The directory holds up to 128 hostnames. Several names can share the same IP. The directory contains no customer domains, login details or private addresses. It does not modify system hostname resolution or DNS records.

Use **Hosting provider** when registering a hostname or choose **Manage** in its row to edit the provider tag. Select an existing label, enter a new one or leave the field blank for **Unassigned**. Tags are visible on the directory server only and do not affect routing checks or the feed sent to peers.

## Connect another node

On the directory server, run the following command from the installed PCP release with the panel environment loaded. Replace the example hostname with a registered peer. This issues a new read-only token for that peer and immediately revokes its previous one. Keep the output private.

```sh
umask 077
php artisan pcp:node-credentials peer.example.com > peer-directory.json
```

Transfer that file securely to the peer as `/etc/parallax-cp/directory.json`. Give only the reader and the system administrator access. For a PCP follower, make the file readable by the panel process, for example with root ownership, the panel group and mode 0640. The path can be overridden with `PCP_DIRECTORY_FILE`. The presence of the file switches the panel to read-only directory mode. The peer still manages its own site expectations.

Run `bin/pcp-nodes` to see the live directory, or `bin/pcp-nodes --json` for scripts. This standalone Python 3 reader also works on a machine without a PCP dashboard. On a cPanel host with PHP 8 and cURL but no Python 3, install `tools/pcp-nodes-php` as `pcp-nodes` instead. Neither reader needs an inbound listener. Both read the same credential file and contact only the configured HTTPS directory server at `/cloud/nodes`. The endpoint returns only names and addresses. Removing a peer revokes its token. Rotate its token to replace a lost credential without losing the directory entry.

Followers cache valid directory data for five minutes. A manual site recheck asks for a fresh copy. If the directory cannot be verified the panel reports that failure and retries after 30 seconds. A removed hostname does not silently redirect existing site checks to another node.

## Check a site

The Sites list checks the primary domain. Open **Domains** for a separate result and an **Edit check** link for each hostname. Making a different name primary preserves the checks on both names. For example, a site's primary name can have a homepage title check while its other names redirect to that homepage.

Each name defaults to the local node. Operators can choose a different node in **Settings** and can optionally set one of two checks.

- Enter the exact homepage title to catch a default virtual host or the wrong site on a shared address. PCP reads at most the first 64 KiB of UTF-8 HTML from the public homepage and compares the first title, with whitespace normalized.
- Enter the expected first HTTPS redirect for an intentional redirect. Use an absolute URL with a path if needed. PCP compares the first response only. Query strings and fragments are hidden and count as a mismatch.

**Sites** loads results as rows enter view. **Overview** shows Google and Cloudflare answers for A and AAAA, CNAMEs, expected addresses, and response details. The public DNS records must all belong to the expected address set. Mixed answers, a different node, unknown IPs, missing records and resolver errors are separate outcomes. A proxy or CDN can hide the origin. Register its web ingress addresses only when those are actually the expected targets.

PCP sends a TLS-verified request for the site's root to each matching public IP with the site's hostname. It uses GET to inspect homepage titles and HEAD for an expected redirect. It never follows a redirect or connects to a mismatched address. A correct IP alone cannot establish which application or release served the request. Even a correct title or redirect verifies only that particular response. Healthy checks are cached for five minutes and failures for 30 seconds. A manual recheck bypasses the panel cache. Public resolvers can still cache old records.

Green indicates a successful local match. On shared addresses an IP match alone is inconclusive. Blue **Redirect OK** confirms the expected first redirect on the local address. Amber **Other node** and **Peer redirect** call out traffic on another node even when its response matches the configured expectation. **Deployed** describes a release on disk and is independent of where public traffic goes.

Assigned clients can view and refresh their own site results. Only operators can edit expectations or view the cloud inventory. Archiving preserves expectations. Removing a domain clears its check. Deleting a site from the panel clears all its checks.

### Connect a domain

In **Domains**, select **Set up DNS** for each attached name. An operator must attach `www` separately if the site will use it. Confirm the owner has authorized the change and the server is ready to serve that name. The panel reads public records and never writes to a DNS provider or issues certificates.

Use the provider’s DNS editor. For example, in the `example.org` zone the root name is usually `@` and the host for `www.example.org` is `www`. Check the zone before using either shortcut. Copy the A and AAAA values shown for that specific hostname. If the address already matches, leave it alone. Check for proxies and CNAMEs before replacing old addresses. Keep mail records intact and verify whether an MX record depends on a web address.

Select **Recheck DNS and HTTPS** after saving. Incomplete results need another check. If a destination is missing, review **Edit check** and **Cloud nodes**. A successful HTTPS response describes the name and addresses tested at the displayed time. It cannot prove ownership or identify a release.

See [fleet reporting](FLEET.md) for evidence about shared ingress, certificate expiry and optional peer inventory.
