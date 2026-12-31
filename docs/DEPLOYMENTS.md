# Deploy and recover a site

Open **Sites → select a site → Deployments** on a prepared Ubuntu host. This works with the pilot and its Aperture account gateways. The dedicated native route installer has its own routing controls and does not manage Git releases.

## Health checks and rollback

An operator can set **Health check path** to a small, read-only endpoint such as `/up` that returns HTTP 200 or 204 when the application is ready. Save tests the current release first. On a new site the first deployment runs the check. **Check now** records a fresh result without changing the active release. An empty path turns off health checks and automatic GitHub deployments.

The host makes a GET request to the hosting record's own HTTPS preview on loopback port 8443. It uses the site's hostname, the local preview CA and a four-second deadline. The endpoint must return a 2xx response without redirects, login or query parameters. Keep the response under 1 MiB. Use **Domains** for [public DNS and destination verification](DESTINATIONS.md).

Every switch from a bundle, GitHub, a file edit, import, restore or manual activation runs through the same release manager. A failed worker update, failed health check or failure to publish the receipt triggers recovery. The host switches back to the previous release and checks it again. A first release that fails is withdrawn. Some visitors may reach the candidate before a check finishes. Rollback changes the code link only. It leaves databases, shared uploads and external effects intact. Plan backward-compatible data migrations separately.

**Deployment history** shows the last 30 activation attempts, newest first. Each entry records the candidate, previous release, source, time in UTC and outcome. **Site releases** lists installed code, including earlier releases from before tracking began. Use **Activate release** for manual recovery. If recovery fails, inspect the active release and worker before retrying. A failed fetch never reaches activation and appears in the GitHub section.

An administrator can also use the local host CLI.

```sh
sudo parallax-cp health-path shop.example /up
sudo parallax-cp check-health shop.example
sudo parallax-cp status shop.example
```

## Connect a GitHub branch

1. Choose a trusted, deployable branch. Keep the configured document root (`public/`, `public_html/` or `httpdocs/`) at the top of the repository with an `index.php` or `index.html`. Build any dependencies and assets in CI first. The host does not run repository setup scripts. Publishing PHP grants the code access to that site's data.
2. Enter `owner/repository` and a branch such as `main` or `release/production`. Choose **Connect repository**. The operator can review the commit on GitHub. Connecting changes no site files.
3. Choose **Deploy commit**. The host fetches that branch from github.com over HTTPS as its unprivileged build account. The commit must still match the reviewed SHA and the site's previous release must be unchanged. If the branch moved, choose **Refresh** and review the new commit. The fetch and archive are limited to 64 MiB per file on disk and the archive to 10,000 entries. Links, Git submodules and Git LFS pointers are unsupported.
4. To deploy future commits automatically, first deploy the branch manually and verify the active release's health. Choose **Enable automatic deployments**. Only enable this for a protected branch with trusted writers. Each poll checks the latest commit, so intermediate pushes can be skipped. A deployment failure pauses automatic deployment for operator review. After a manual rollback or file change, polling pauses when it detects the changed active release. A branch lookup failure is retried on the next poll.
5. **Disconnect** removes the connection and leaves installed releases alone. Archiving disables automatic deployments. Restoring requires a new opt-in. Deleting the site removes the panel connection. Remove unused credentials separately.

Only operators see repository details and change settings. Assigned hosting clients retain access to release history and activation.

### Private repositories

On the host, put a [fine-grained GitHub token](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens) scoped to the single repository with read-only **Contents** access in `/var/lib/parallax-cp-host/sites/<hosting-record>/github-credential.json`. Use a root-owned regular file with mode 0600 and protected parent directories. Use a private editor and keep credentials out of shell history, deployment scripts and Git. The repository spelling must match the connection exactly.

```json
{"repository":"owner/repository","token":"REPLACE_IN_PRIVATE_EDITOR"}
```

Public repositories need no credential. The panel stores the repository, branch and commit tracking information. The token stays on the host. Revoke access on GitHub when retiring a credential.

## Upgrade an existing host

Update the panel and host code together, back up the database, then run the migration as the panel user. The pilot installer includes the timer. For a manual upgrade, install the units from the active release and start the timer once the new panel and operations service are available.

```sh
cd /opt/parallax-cp/current
sudo -u parallax-panel env PCP_ENV_FILE=/etc/parallax-cp/dashboard.env php artisan migrate --force --path=database/migrations/2026_12_31_000017_github_deployments.php
sudo install -m 0644 deploy/github/parallax-cp-github.service deploy/github/parallax-cp-github.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now parallax-cp-github.timer
systemctl status parallax-cp-github.timer
```

The timer runs `php artisan pcp:github-poll` as the panel user one minute after each completed poll. There is no public webhook. Only explicitly enabled connections are checked. The host needs Git, curl, `prlimit` from util-linux and outbound HTTPS to github.com. Inspect `journalctl -u parallax-cp-github.service` for poll errors.
