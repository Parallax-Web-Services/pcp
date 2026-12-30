# Connect a Slipstream worker to a Linux host

A Slipstream worker running Codex can check a host through its existing OpenSSH client. The integration runs locally over MCP stdio. It requires no PCP account, agent on the target, cloud API key, inbound worker port or shared Parallax service. Use the [panel connection](MCP.md) for site ownership and public DNS checks.

## Prepare the worker

Use a dedicated worker account and a trusted checkout of this repository. Only enable a connection for workspaces allowed to see that host's diagnostics. Other processes running under the same account may have direct access to its SSH credentials. Isolate unrelated customers with separate worker accounts or containers.

1. Give the worker a dedicated, unprivileged SSH identity for the target. Configure an OpenSSH alias such as `customer-web` for that identity in the worker account. Independently verify the host key and install it in the account's known hosts file. Keep private keys and passphrases in the SSH agent or the account's protected SSH files. Restrict the remote account as well.
2. Check that the Linux target provides `awk`, `df` and `/proc`. Optional service checks use systemd and `systemctl`. Optional application checks use `curl` on the target.
3. On the worker, use PHP 8.3 or later with the extensions required by this checkout, Composer and OpenSSH. Run the following from the worker checkout as the account that launches Codex. Use a separate checkout without a panel's environment or secrets.

```sh
composer install --no-dev --optimize-autoloader
php artisan package:discover
bin/pcp-worker install
export PATH="$HOME/.local/bin:$PATH"
```

The installer links `~/.local/bin/pcp-worker` to this checkout. It leaves existing files and client settings intact. Keep the checkout in place. You can also run `bin/pcp-worker` directly.

## Add and verify a connection

Choose a display label safe to share with the assistant. Use 1–40 lowercase letters, digits, underscores or hyphens, beginning with a letter. The second argument is a local SSH alias, with the user and port already configured in OpenSSH.

```sh
pcp-worker add west customer-web
pcp-worker list
pcp-worker test west
pcp-worker config west
```

Only `test` contacts a host during onboarding. It runs each enabled check, prints JSON and exits zero when the host check succeeds, every approved service is loaded and active, and every approved endpoint returns HTTP 2xx. It stops on a host check failure. For example, an HTTP 503 produces a failed test with the actual status. No response body, headers, raw SSH output or private key material is returned.

To include optional checks on another connection, name specific services and HTTP endpoints when registering it.

```sh
pcp-worker add east customer-api --service=nginx.service --service=php8.3-fpm.service --app=store:8080/health
pcp-worker test east
pcp-worker config east
```

Each connection supports up to 16 optional checks. Use only small, safe, unauthenticated health endpoints where GET has no side effects. The worker requests `http://127.0.0.1:8080/health` **on the target** in this example. It disables curl configuration and proxies, does not follow redirects, and sets a three-second timeout and a one MiB curl size limit. Paths accept letters, numbers, slashes, underscores and hyphens. The assistant cannot supply a URL, headers, credentials, port or path. Service names must be literal `.service` units.

## Connect the client

Run `pcp-worker config west` and review the generated TOML. Merge the printed block into the **worker account's** Codex configuration, normally `~/.codex/config.toml`. Keep unrelated entries intact. Resolve any duplicate server name before saving. Restart the worker's Codex process so it loads the entry. A client that accepts an `mcpServers` object can use `pcp-worker config west --format=json`. Client configurations contain local paths, a public label and a registration identifier. Keep them local.

The integration relies on an executor that permits local stdio MCP servers and reads that client configuration. A runner that explicitly disables MCP or supplies an empty tool configuration will not load the entry. No Slipstream server deployment or shared workspace setting is changed.

Ask the assistant to check host health on **west** and confirm the returned target label and UTC sample time. For **east**, try asking whether `nginx.service` is active and what HTTP status the store health endpoint returned.

| Tool | Input | Result |
| --- | --- | --- |
| `pcp_ssh_health` | None | Uptime, logical CPU count, 1/5/15-minute load averages, total and available memory, root filesystem capacity and usage |
| `pcp_ssh_service` | One approved `name` such as `nginx.service` | systemd load and active states |
| `pcp_ssh_application` | One approved `name` such as `store` | HTTP status and elapsed milliseconds from the target |

All results include `target` and `checkedAt` from the worker clock. Memory and disk sizes use bytes. Older Linux kernels may omit available memory, reported as null. CPU and RAM describe the Linux view in `/proc`, which can exceed a container's assigned quotas. A healthy loopback endpoint does not establish whether external DNS, TLS or routing works.

## Audit, revoke and troubleshoot

Profiles live in `$XDG_CONFIG_HOME/pcp-worker` or `~/.config/pcp-worker`. Set `PCP_WORKER_HOME` to an absolute dedicated directory to override the location before registration. The worker requires a private directory (0700) and private files (0600). Never store credentials in labels, aliases, unit names or paths.

The local `audit.jsonl` records registrations, removals and calls to enabled probes, including rejected arguments. A request ID links the start and completion records. Records include UTC time, label, tool, approved choice and a sanitized outcome. An `ok` audit outcome indicates the probe ran, even if the application returned HTTP 503. Invalid tool names rejected by MCP before dispatch never reach the probe log. Audit records omit raw inputs, SSH aliases, URLs, credentials and probe output. Arrange retention or rotation under the worker account. The log is local and writable by that account. A failed audit write blocks new probes.

```sh
pcp-worker remove west
```

Remove the corresponding client entry and restart the client. Removal blocks subsequent probes from running managed sessions. A probe already in progress can finish. To change the allowlist, remove the connection, register it again, test it, and replace its previous client block. Each registration has a new identifier. The old block cannot reconnect if the same label is reused. Removing a profile leaves the underlying SSH authorization and local audit log intact. Revoke the SSH identity separately when access should end.

| Symptom | Operator check |
| --- | --- |
| Host key verification failed | Verify the target fingerprint independently before changing known hosts. |
| Authentication failed | Check the unprivileged account, authorized identity and worker agent availability. |
| Timeout or connection failure | Verify the alias and route from the worker. SSH uses one four-second connection attempt with an eight-second overall limit. |
| Unexpected probe response | Check the target utilities and remove output from noninteractive login scripts. |
| Worker audit unavailable | Check the directory owner, permissions and disk space. |
| Connection removed or changed | Run `pcp-worker list` and regenerate the entry for the intended profile. |

Existing `php artisan pcp:mcp-ssh customer-web` configurations remain health-only. Add `--label=west` for a display name. Otherwise the label defaults to `ssh-host`. These direct invocations use the same local audit directory and bypass managed profiles. Stop the client process and remove the direct entry to disconnect it.
