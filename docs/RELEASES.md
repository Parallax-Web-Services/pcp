# Build a PCP dashboard and worker release

Use `bin/pcp-build-release` on a trusted Linux build host with Git, Python 3.10+, PHP 8.3+, the extensions required by `composer.lock` (including PDO SQLite and ZIP), Composer 2 and an output directory that supports hard links. Choose a reviewed **local** Git commit, tag or branch. The build executes that revision's PHP code during package discovery and route validation.

```sh
version="$(git rev-parse --verify HEAD)"
out="$(mktemp -d)"
bin/pcp-build-release "$version" "$out"
name="pcp-$(printf '%.12s' "$version")"
(cd "$out" && sha256sum -c "$name.tar.gz.sha256")
tar -xOf "$out/$name.tar.gz" "$name/release.json"
```

Both arguments are optional. The defaults are `HEAD` and `./dist`. An existing archive or checksum with the same name stops the build. Use a new directory to rebuild the same revision. Only committed files at the requested revision are packaged. Commit new files before cutting a release.

Composer installs the locked production dependencies in a temporary source tree. Plugins, scripts and development dependencies are disabled. The build uses a clean Composer home and the local package cache. With a warm cache, prepend `COMPOSER_DISABLE_NETWORK=1` to the build command for offline operation. Set `COMPOSER_CACHE_DIR` to select a different cache. An offline build fails if a required dependency is missing.

The build validates the manifest and runtime platform, checks the lock file stayed unchanged, runs Laravel package discovery and inspects the route list for login, servers, account tokens and the MCP endpoint. It checks the SSH worker command and the connection helper when available at the requested revision. It does not migrate databases, contact SSH targets, enable host services or activate a release.

## Archive contents

The gzip tarball contains one directory named `pcp-<first 12 commit characters>`. It includes the dashboard, bundled Composer dependencies, package discovery manifests, migrations, MCP server and worker, local probes, migration helpers, deployment templates and documentation from that revision. Its `release.json` contains the full Git commit and SHA-256 digest of `composer.lock`. Keep the sidecar checksum alongside the archive and distribute both through a trusted channel. Confirm the expected full commit before activation.

The package excludes the working tree's environment, local vendor tree, storage, databases, host profiles, Git history, tests and upstream submodules. The builder checks for sensitive filenames, private key markers and links. Review committed code and documentation for embedded credentials before publishing. The build does not require panel keys, accounts or provider-specific configuration.

To inspect the release in a new directory after verification, use the following commands.

```sh
inspect="$(mktemp -d)"
tar -xzf "$out/$name.tar.gz" -C "$inspect" --strip-components=1
php "$inspect/artisan" route:list --path=mcp
php "$inspect/bin/pcp-worker" --help
```

Use the bundled dependencies. Keep each installation's own environment, application key, persistent database and writable storage separate from the release tree. The host automation and service templates are optional and require their own operator approval. For an independent worker, follow [Slipstream worker setup](SLIPSTREAM-WORKER.md) from the extracted directory, skipping the Composer and package discovery commands.
