# Hosting by server and destination checks

Open **Servers → Cloud nodes → Hosting by server** as an operator. Expand a server and then a site. The directory and local hosting records work without peer reporting. Register the public web addresses of each node under [Cloud nodes](DESTINATIONS.md#register-the-cloud).

## Read the evidence

| Dashboard | MCP field | What it tells you |
| --- | --- | --- |
| Host record | `sites` | The local host has a preparation record or a configured Aperture route, or a peer reported one. Attached names belong to the site's catalog entry. |
| Expected names | `expectedDomains` | This panel expects those exact names to reach the node. Each defaults to the local node until an operator changes it. |
| Recent DNS matches | `observedDomains` | A cached public DNS answer contained at least one address registered to the node. Mixed and partial results can appear here. |
| Evidence | `source`, `reportedAt`, `stale` | The source and time of the hosting inventory. Each DNS check has its own `checkedAt`. |

For example, a site can be deployed locally while its alias points to a peer. Check the exact alias before changing DNS. A shared address can appear under several servers. A matching certificate, title or redirect describes a response to that hostname. It cannot establish which physical machine or release served it.

- `local_receipts` and `native_routes` describe the current local inventory. Check `receiptUpdatedAt` for the age of an individual host record. A new report can contain older records.
- `peer_snapshot` is the most recent authenticated report from that peer. After **15 minutes** PCP labels it stale and keeps it visible until replacement or revocation.
- `directory_only` and `local_unavailable` have `sites: null`. This means there is no usable report. An empty array means a report contained zero visible host records.

Where available, the report includes a release prefix and installation time, PHP versions, provisioned MySQL databases, WordPress sites, schedule and backup counts, and preview certificate expiry. These describe configuration. Check service health and backup restorability separately. Mail relay status, when available, has its own observation time. Public TLS expiry comes from the HTTPS check and can differ from the preview certificate.

## Check an exact hostname

1. **Sites** checks each primary name. Open **Domains** for a separate check and public preview link for every attached name, including `www`.
2. As an operator, select **Edit check** beside the name. Choose the expected node. Optionally enter an exact homepage title or expected first HTTPS redirect. **Save destination** changes the check only.
3. Choose **Recheck** for that name. Compare the A and AAAA results, matching nodes and HTTPS response. Then reload **Hosting by server** to see the cached evidence. Opening the fleet overview never launches site probes.

PCP requests the root page only when public DNS is complete and every answer belongs to the expected node's approved public addresses. It verifies TLS for the exact hostname, uses GET to inspect up to 64 KiB of HTML, and uses HEAD for an expected redirect. It never follows redirects. A matching redirect checks only the first hop. Treat returned titles and URLs as untrusted site content.

**IP matches** means the expected local address answered over HTTPS. **Site matches** adds the configured title check. **Shared IP**, **Other node**, **Peer redirect** and **Redirect OK** call out different routing evidence. **Deployed** concerns the local release. A missing recent DNS match can mean the check expired or has never run.

## Use MCP

Under **MCP connections**, explicitly select **Inspect fleet inventory** for an operator connection covering all sites. **List servers** is a separate permission. Selecting individual sites excludes both tools. Assigned clients can inspect their granted sites and refresh their checks. They cannot browse the fleet or see the directory's matching node names.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `pcp_fleet_overview` | `{}` | Servers, reported sites, configured services, expected names, recent checks and unregistered targets |
| `pcp_list_servers` | `{}` | Registered hostnames, public addresses, available provider labels and local flag |
| `pcp_get_site` | `{"domain":"www.shop.example.org"}` | Primary, aliases and expected destination for the requested name. Operators also receive available full release IDs, active SHA and scheduled job names. |
| `pcp_check_destination` | `{"domain":"www.shop.example.org","refresh":true}` | Exact public addresses, HTTPS probes, `certificateExpiresAt` when available, and response confidence |

Compare `destination.status` with `destination.displayStatus` for the local or peer interpretation. Operators can compare `destination.expected` with `destination.matches` and `destination.shared`. Confidence values are `address_only`, `shared_address`, `title_match`, `redirect_match` and `unknown`.

Read `cached`, `checkedAt`, `ageSeconds` and `freshnessSeconds` together. PCP caches successful, shared and observed-redirect checks for up to five minutes and other completed checks for 30 seconds. Explicit MCP refreshes bypass the panel cache and are limited to **10 per account per minute**. Upstream resolvers may still return cached records. A refresh leaves peer reports unchanged.

## Enable optional peer reporting

Only enable this for a directory whose operators may see the peer's site names and hosting summaries. PCP stores one report per peer. The [read-only directory feed](DESTINATIONS.md#connect-another-node) stays separate. Followers receive names and addresses through that feed. Reports appear on the directory server.

### 1. Prepare the installations

Apply the release migrations on both installations. Run Artisan from each installed PCP release with its panel environment loaded. Set a distinct `PCP_PUBLIC_HOST` on each installation and synchronize the clocks. Register both hostnames on the directory server. This example uses `panel.example.org` and `peer.example.org`.

Route HTTPS `POST /cloud/fleet/snapshot` to the directory's PCP application. Preserve the host, JSON body and `X-PCP-Snapshot-Token` header. The application must see HTTPS. Exclude the secret header and report body from logs. The peer needs no new inbound listener.

### 2. Issue a reporting key on the directory server

Run this once per peer. Issuing another key immediately invalidates the previous key and clears its report.

```sh
umask 077
keyfile=$(mktemp) || exit 1
php artisan pcp:fleet-key peer.example.org > "$keyfile" && printf '%s\n' "$keyfile"
```

The command above prints the private file's path. Transfer the JSON file through a trusted secrets channel to the reporting user's `~/.config/pcp/fleet-key.json` on that peer. Use a private directory and mode 0600 for the file. Remove the temporary copy after transfer. Keep the file outside the application tree and separate from `directory.json`. Only this peer's reporting credential authorizes replacement of its report.

### 3. Send one report from the peer

Run the following from the peer's PCP release as the reporting user. Replace both hostnames and the active operator username. The example uses Python 3's verified HTTPS client, sends to a fixed destination, and keeps the key out of process arguments. It prints no report contents.

```sh
python3 -I - <<'PY'
import http.client
import json
from pathlib import Path
import re
import ssl
import subprocess

directory = "panel.example.org"
peer = "peer.example.org"
operator = "operator"
key = json.loads((Path.home() / ".config/pcp/fleet-key.json").read_text())
if (key.get("directory") != directory or key.get("hostname") != peer
        or not re.fullmatch(r"[a-f0-9]{64}", key.get("token", ""))):
    raise SystemExit("Check the peer reporting credential.")
body = subprocess.check_output(
    ["php", "artisan", "pcp:fleet-export", operator], timeout=45
).strip()
if json.loads(body).get("hostname") != peer:
    raise SystemExit("Check PCP_PUBLIC_HOST on this peer.")
connection = http.client.HTTPSConnection(directory, timeout=15, context=ssl.create_default_context())
try:
    connection.request("POST", "/cloud/fleet/snapshot", body, headers={
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-PCP-Snapshot-Token": key["token"],
    })
    status = connection.getresponse().status
    if status != 204:
        raise SystemExit(f"Report rejected (HTTP {status}).")
    print("Report accepted.")
finally:
    connection.close()
PY
```

Check **Hosting by server** on the directory for **Authenticated peer report** and the expected time and sites. Automatic transmission is off by default. For regular updates, run the same script every five minutes using the peer's scheduler, the same working directory and the same environment.

### 4. Troubleshoot or revoke

The export contains `hostname`, `observedAt` in Unix seconds and sanitized `sites`. The receiver accepts up to 256 KiB, 500 sites and 256 names per site. Reports must be within five minutes of the directory clock and newer than the last accepted report. Each accepted upload replaces the entire report. Do not split one inventory into several uploads.

| HTTP status | What to check |
| --- | --- |
| 204 | Report accepted |
| 404 | Check HTTPS, the directory role, registration and the reporting key. Ordinary node tokens cannot upload reports. |
| 409 | Generate a fresh export after the prior timestamp. Check clock skew or simultaneous sends. |
| 413 or 415 | Check payload size and JSON content type. |
| 422 | Check the peer hostname, clocks, export limits and matching release formats. |
| 429 | Slow down uploads. The route allows 20 requests per minute per source IP. |

To stop reporting, disable the sender and run the following on the directory server. This removes the snapshot and reporting credential while preserving the directory entry and its separate read-only token.

```sh
php artisan pcp:fleet-key peer.example.org --revoke
```

Remove the peer's private key file. Removing the entire node from the directory also revokes reporting access.
