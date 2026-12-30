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
