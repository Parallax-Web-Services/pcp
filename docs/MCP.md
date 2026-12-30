# Connect an AI assistant to hosting

A hosting company can offer read-only tools through its own panel. A customer with an authorized SSH account can also run a health check from a trusted worker such as a Slipstream worker running Codex. The two connections are independent. Neither requires a central Parallax service.

## Choose the connection

| What you have | Where the MCP server runs | What the assistant can check |
| --- | --- | --- |
| A PCP account | The hosting company's panel, over HTTPS | Assigned sites, domain aliases, DNS and HTTPS responses. Operators also see the cloud directory. |
| SSH access to a Linux machine | The customer's trusted worker, over local stdio | Uptime, load averages, available memory and root filesystem usage on one configured host |

For example, ask “Which site owns this domain, where does it point, and did the expected homepage load?” Use the panel connection for that question. An SSH health check alone cannot establish where public traffic goes.

## Connect a panel

1. Open **MCP connections** in the dashboard. Create a token for one device or integration. Choose 1 to 90 days, with a default of 30.
2. Save the token when it appears. PCP stores a hash and displays the secret only in that response. Supply it through your client's secret manager or the environment of the process that runs your client. Keep it out of URLs, prompts and repositories.
3. For a Streamable HTTP client that supports a bearer token, use the endpoint shown on that panel and send the token in the `Authorization: Bearer` header. This release uses personal access tokens. It does not implement an OAuth consent flow.
4. For [Codex](https://developers.openai.com/codex/mcp/), set `PCP_MCP_TOKEN` through the client's environment and add the following entry to `~/.codex/config.toml`, replacing the hostname. Restart the client.

```toml
[mcp_servers.hosting]
url = "https://panel.example.org/mcp"
bearer_token_env_var = "PCP_MCP_TOKEN"
```

Use a separate server name, token and environment variable for each provider. A token from one independent installation is not valid on another. Under **MCP connections**, check when each token was last used or choose **Revoke** to end access. The time shown can lag by five minutes.

| Tool | Arguments | Result |
| --- | --- | --- |
| `pcp_list_sites` | Optional `query`, `limit` (1–100, default 50), `offset` (0–100000) | Active hosting sites matching a domain or alias. Counts group www aliases. |
| `pcp_get_site` | `domain` | Primary name, aliases, local deployment status and the primary name's configured destination. |
| `pcp_check_destination` | `domain` | Public DNS and HTTPS check for that exact attached name, including the displayed destination status. |
| `pcp_list_servers` | None, operators only | Registered names, addresses, local node flag and available provider tags. |

The server checks the token and account on every request. Client tokens follow current hosting grants. Builder access alone grants no hosting access. Archiving hides the site and all its names. The tools cannot publish, change DNS, edit sites, start jobs or run shell commands. Public titles and redirects are untrusted site data. A redirect check verifies only the first response. See [destination checks](DESTINATIONS.md) for cache and shared-address behavior.

### Host setup

Install the locked dependencies with `composer install --no-dev --optimize-autoloader`, refresh package discovery with `php artisan package:discover` and apply the panel migrations before switching releases. Set `PCP_PUBLIC_HOST` to the panel's public hostname. Keep `APP_DEBUG=false`. The MCP server advertises the configured panel brand.

Route `POST /mcp` to the same application as the dashboard. Preserve the Authorization, Host, Origin and MCP headers. The application must see the request as HTTPS. HTTP is supported only for a local loopback client and listener with `APP_ENV=local`. A supplied Origin must match the endpoint's origin. The transport uses [Laravel MCP](https://laravel.com/docs/13.x/mcp) and [Streamable HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) without a persistent session or a standalone event stream. Dashboard cookies and node directory tokens cannot authenticate MCP requests.

## Connect a worker over SSH

Use this when the target has Linux, SSH, `awk`, `df` and `/proc` but no panel integration. Install the PCP checkout and its Composer dependencies on the **worker**. No PHP, database or PCP installation is needed on the target. On the worker, configure a dedicated, unprivileged OpenSSH alias and verify its host key independently. Keep credentials in the worker's SSH configuration or agent.

For a Slipstream worker using Codex, add this entry to the configuration of the **worker account**. Replace the absolute path and the SSH alias. Start a separate process for each authorized target. Only enable a connection for tasks and workspaces allowed to see that host's metrics.

```toml
[mcp_servers.host_health]
command = "php"
args = ["/opt/pcp/artisan", "pcp:mcp-ssh", "customer-web"]
```

The only tool is `pcp_ssh_health`. It takes no arguments. The alias is fixed when the process starts. The check runs a fixed command without sudo, prompts, forwarding or new host-key trust. Failures return a generic error. Check the alias, verified host key and permissions locally. The panel endpoint has no access to this tool. Restrict the SSH account itself as well, since other processes running as the worker user may have independent SSH access.
