# Manage access and review changes

Use **MCP connections** in the panel. The installation serves its own branding, accounts and policies. Start with the [connection guide](MCP.md). An existing read token keeps its original tool set when the panel is updated.

## Account controls

**Plans & usage** lets an operator set an account's plan name, monthly tool calls, number of unexpired tokens and expiry date. With no plan, the default is unrestricted self-hosted access within the account's permissions. Blank limits remove the corresponding restrictions. A limit of zero prevents new calls or new tokens. Expiry blocks connections and new approvals. Token limits apply at issuance, including OAuth. Revoke unwanted tokens separately. The allowance resets on the first of the month in UTC. No invoicing or payment service is connected.

**Activity** shows each account its own activity and lets operators review the installation. Open the token number to narrow the list. Admitted tool calls count once, including failed checks. Discovery, approvals, disallowed tools and quota rejections do not count. An authenticated call records the tool, token ID, account, time, outcome and a validated hostname when applicable. The event log excludes raw payloads, responses and secrets. Change requests separately retain the exact operational inputs for review. Protect the database and its backups. Plan retention to preserve at least the current month's usage records.

## Request and approve a change

1. Create an operator personal token and select the minimum tools and sites. Under **Request changes** choose each operation explicitly. Client and OAuth connections cannot request changes. The native hosting backend does not provide these controls.
2. Call the chosen tool with an attached `domain` and the additional inputs below. The site must have a host receipt. A pending request returns its ID and expiry. Identical pending requests on the same token share one ID.
3. Open **Approvals** within 15 minutes. Check the requester, token, hosting record, hostname, current release and inputs against your intended change. Choose **Reject** or type the exact requested hostname and choose **Approve and run**. The operator may also be the token owner. The MCP client cannot approve a request.
4. PCP rechecks the connection, account, plan expiry, site, current release, relevant job and socket before dispatch. Archive or delete invalidates pending requests. A request can be claimed once. A host response of success confirms the host command. Verify the desired outcome independently, especially for certificate renewal and public DNS. If an operation stays running or is unconfirmed, check the host before making any new request. PCP never automatically retries it.

| Request tool | Extra input | Host operation |
| --- | --- | --- |
| `pcp_request_release` | `release` | Activate a different installed release by full hash, including rollback |
| `pcp_request_disable_job` | `job` | Disable an existing scheduled job by name |
| `pcp_request_deploy` | `release` | Deploy a bundle already staged by the operator |
| `pcp_request_backup` | None | Start the site's backup command |
| `pcp_request_tls` | None | Run renewal for a certificate named for the requested hostname |
| `pcp_request_service` | None | Reload the single service configured for the site |
| `pcp_request_dns` | `address` | Set an allowed public A or AAAA address for the requested name |

## Optional host policy

The first two tools use the existing PCP host socket. The remaining tools require a separate adapter. Leave `PCP_ACTION_SOCKET` unset until a host administrator installs and reviews a compatible adapter. Setting it exposes the request options to operators. The example adapter checks its own policy on every dispatch and refuses operations absent from that policy.

On a systemd host, review [the adapter](../host/approved_actions.py), [example policy](../deploy/mcp/policy.example.json) and socket units first. It runs privileged fixed commands and trusts the panel process to enforce human approval. Limit membership of the socket group to the panel. Use only root-owned, protected, real files and directories for the policy, commands, bundles and hook. Keep deployment staging outside panel and customer write access.

1. Create `/etc/parallax-cp/approved-actions.json` using the example as a starting point. Set owner root and mode 0600. Use stable hosting record names as top-level keys. Omit any operation you do not want. A site may have only one configured service. Avoid shared services whose reload would affect unrelated customers.
2. Backup and deployment need the compatible `/usr/local/sbin/parallax-cp` CLI. Stage a verified bundle at `/var/lib/parallax-cp-host/approved-bundles/<hosting-record>/<full-hash>.bundle`. Use 40 or 64 lowercase hexadecimal characters and ensure the intended commit matches the bundle. Certificate names must be individually listed and already managed by `/usr/bin/certbot`.
3. DNS requires an explicit list of canonical addresses for each permitted hostname and a provider-specific executable at `/etc/parallax-cp/set-dns-address`. It receives exactly the hostname, record type and address, and must exit zero only on success. Keep provider credentials on the host. An empty list authorizes no changes.
4. After checking prerequisites, install the files below as the host administrator. The sample uses group `parallax-panel`. Change that group if necessary before enabling the socket.

```sh
install -D -o root -g root -m 0755 host/approved_actions.py /usr/local/libexec/pcp-approved-actions.py
install -o root -g root -m 0644 deploy/mcp/pcp-approved-actions.socket deploy/mcp/pcp-approved-actions@.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now pcp-approved-actions.socket
```

Set `PCP_ACTION_SOCKET=/run/pcp-approved-actions.sock` in the panel environment and reload the panel configuration. Test on a dedicated non-customer site. Commands have an 80-second timeout and may already have changed host state if they time out. To withdraw access, unset the panel setting, reload configuration and disable the socket. Review any work already running.

## Stage a static Infinity release

A host administrator can turn one approved Slipstream ZIP into the same Git bundle the deployment adapter accepts. Staging leaves the active site alone. Only the local host CLI can stage a build. The MCP client and dashboard cannot supply an artifact URL, token or destination path.

1. Choose a prepared hosting record intended for static content. Check its webroot and currently installed release in **Sites → Deployments**. Save the full active hash from `parallax-cp status festival.example` before deploying. A first release has no previous version to recover.
2. Install the reviewed Slipstream `tools/infinity-release/install.py` as `/opt/infinity-release/install.py` on the host. Use a root-owned file and real directories without group or other write access. Create the protected directory `/var/lib/parallax-cp-host/approved-bundles/festival.example` as root with mode 0700. Substitute the stable hosting record for the example name.
3. Add the reviewed build to that record in `/etc/parallax-cp/approved-actions.json`. Keep the other policy entries. Copy the build ID, source revision and ZIP SHA-256 from the release approval. The example values are placeholders.

```json
{
  "festival.example": {
    "deploy": true,
    "infinity-static": {
      "origin": "https://ci.example",
      "build": "42",
      "revision": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "sha256": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
    }
  }
}
```

4. Inject a short-lived token scoped to that build as `SLIPSTREAM_RELEASE_TOKEN` in the host administrator's environment. Keep the token out of arguments, policy and logs. Run `parallax-cp stage-infinity festival.example` with shell tracing off and remove the token from the environment afterward. The installer verifies both response headers and the ZIP digest, checks the archive and extracts it privately. The build needs a nonempty root `index.html`. PCP wraps the files in the configured document root. The commit records the site and approval.
5. Compare the staged receipt with the approval. Submit the returned **release** hash to `pcp_request_deploy` for this hosting record. **revision** identifies the original source. Verify the active release again in **Approvals**. Approval installs and switches the site. Check the served content and a known asset immediately. PCP does not automatically roll back a failed health check.
6. To recover an installed version, submit its full hash to `pcp_request_release`, approve the switch and verify the site again. If a bundle should no longer be eligible for deployment, remove it from the protected staging directory. Changing a build approval only changes future staging.

For a local rehearsal, set `PCP_TEST_INFINITY_INSTALLER` to a reviewed copy of Slipstream's installer and run `python3 -B -m unittest discover -s tests -p test_infinity_stage.py -v`. The integration test uses a temporary host tree and a loopback server.
