<?php

namespace App\Services;

use DomainException;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;
use JsonException;

final class FleetInventory
{
    public function __construct(
        private NodeDirectory $directory,
        private Hosting $host,
        private NativeHosting $native,
        private SiteDns $dns,
        private HedwigStatus $mail,
    ) {}

    /** Keep host configuration, expected routing and cached observations independent. */
    public function overview(array $servers, array $visible): array
    {
        $now = time();
        $local = $this->directory->local();
        $nodes = array_column($servers, 'addresses', 'hostname');
        $counts = array_count_values(array_merge([], ...array_values($nodes)));
        if (! isset($nodes[$local])) {
            array_unshift($servers, ['hostname' => $local, 'addresses' => [], 'local' => true, 'provider' => null]);
        }
        $snapshots = $this->directory->follower() || ! Schema::hasTable('fleet_snapshots') ? collect()
            : DB::table('fleet_snapshots')->whereNotNull('observed_at')->get(['hostname', 'observed_at', 'sites'])->keyBy('hostname');
        $mail = $this->mail->read();
        $expected = $observed = $checks = $unregistered = [];
        $targets = DB::table('site_destinations')->get()->keyBy('domain');
        foreach ($visible as $site) {
            foreach ($site['domains'] as $name) {
                $saved = $targets->get($name);
                $node = $saved->node ?? $local;
                $target = ['node' => $node, 'redirect' => $saved->redirect ?? null, 'title' => $saved->title ?? null];
                if ($node !== $local && ! isset($nodes[$node])) {
                    $unregistered[] = ['domain' => $name, 'node' => $node];
                }
                $expected[$node][] = $name;
                $result = $this->dns->cached($name, $target, $nodes);
                if (! $result) {
                    continue;
                }
                $destination = $result['destination'];
                foreach ($destination['matches'] as $candidate => $addresses) {
                    $observed[$candidate][] = $name;
                }
                $expiry = array_column($destination['https'], 'certificateExpiresAt');
                $checks[$node][] = [
                    'domain' => $name, 'checkedAt' => $result['checkedAt'], 'status' => $destination['displayStatus'],
                    'matchingNodes' => array_keys($destination['matches']), 'confidence' => $destination['confidence'],
                    'earliestCertificateExpiry' => $expiry ? min($expiry) : null,
                ];
            }
        }
        try {
            $localSites = $this->localSites($visible);
        } catch (DomainException) {
            // A mount or receipt failure must never look like a successful report of zero sites.
            $localSites = null;
        }
        foreach ($servers as &$server) {
            $name = $server['hostname'];
            $peer = $snapshots->get($name);
            $source = 'directory_only';
            $reported = $sites = null;
            if ($server['local'] && $localSites === null) {
                $source = 'local_unavailable';
            } elseif ($server['local']) {
                $source = $this->native->enabled() ? 'native_routes' : 'local_receipts';
                $sites = $localSites;
                $reported = $now;
            } elseif ($peer) {
                $source = 'peer_snapshot';
                $sites = json_decode($peer->sites, true, 8, JSON_THROW_ON_ERROR);
                $reported = (int) $peer->observed_at;
            }
            $services = $sites === null ? [] : $this->services($sites);
            if ($name === config('hedwig.host') && $mail['checked'] !== null) {
                $services['mailRelay'] = ['state' => $mail['state'], 'checkedAt' => gmdate('c', $mail['checked'])];
            }
            $server += [
                'shared' => (bool) array_filter($server['addresses'], fn ($ip) => $counts[$ip] > 1),
                'source' => $source, 'reportedAt' => $reported ? gmdate('c', $reported) : null,
                'stale' => $reported ? $reported < $now - 900 : null,
                'services' => $services, 'sites' => $sites, 'expectedDomains' => $expected[$name] ?? [],
                'observedDomains' => $observed[$name] ?? [], 'checks' => $checks[$name] ?? [],
            ];
        }
        unset($server);

        return [
            'generatedAt' => gmdate('c', $now), 'local' => $local, 'total' => count($servers), 'servers' => $servers,
            'unregisteredTargets' => $unregistered,
        ];
    }

    /** Export only records present on this host. Directory-only sites have no placement evidence. */
    public function localSites(array $visible): array
    {
        $native = $this->native->enabled();
        $receipts = config('pcp.receipts');
        if (! $native && (! is_dir($receipts) || ! is_readable($receipts))) {
            throw new DomainException('Host receipts unavailable.');
        }
        $sites = [];
        foreach ($visible as $key => $site) {
            if (! $site['configured']) {
                continue;
            }
            try {
                $receipt = $native ? null : $this->host->receipt($key);
            } catch (JsonException|\ErrorException) {
                throw new DomainException('Host receipts unavailable.');
            }
            if (! $native && (! $receipt || ($receipt['domain'] ?? $key) !== $key)) {
                throw new DomainException('Host receipts unavailable.');
            }
            $sha = $receipt['active'] ?? null;
            $active = is_string($sha) && preg_match('/^(?:[a-f0-9]{40}|[a-f0-9]{64})$/D', $sha) ? $sha : null;
            $releases = $receipt['releases'] ?? null;
            $installed = $active && is_array($releases) ? collect($releases)->firstWhere('sha', $active) : null;
            $updated = $native ? null : @filemtime($receipts.'/'.$key.'.json');
            $php = $receipt['php'] ?? null;
            $sites[] = [
                'record' => $key, 'primary' => $site['primary'], 'domains' => $site['domains'],
                'localStatus' => $native ? 'route_configured' : ($active ? 'deployed' : 'prepared'),
                'receiptUpdatedAt' => $updated ? gmdate('c', $updated) : null,
                'php' => is_string($php) && preg_match('/^\d{1,2}\.\d{1,2}(?:\.\d{1,3})?$/D', $php) ? $php : null,
                // Host preparation provisions one MySQL schema and PHP pool per site account.
                'database' => ! empty($receipt['user']) ? 'mysql' : null,
                'wordpress' => isset($receipt['wordpressPrefix']),
                'activeReleasePrefix' => $active ? substr($active, 0, 12) : null,
                'activeInstalledAt' => $this->date($installed['installed'] ?? null),
                'releaseCount' => is_array($releases) ? count($releases) : null,
                'backupCount' => is_array($receipt['backups'] ?? null) ? count($receipt['backups']) : null,
                'scheduleCount' => is_array($receipt['schedules'] ?? null) ? count($receipt['schedules']) : null,
                'importedScheduleCount' => is_array($receipt['restored_schedules'] ?? null) ? count($receipt['restored_schedules']) : null,
                'previewCertificateExpiresAt' => $this->date($receipt['certificate_expires'] ?? null),
            ];
        }

        return $sites;
    }

    private function date(mixed $value): ?string
    {
        $time = is_string($value) && strlen($value) <= 64 ? strtotime($value) : false;

        return $time === false ? null : gmdate('c', $time);
    }

    /** Counts describe configuration recorded by the host. Runtime health requires a separate check. */
    private function services(array $sites): array
    {
        $records = collect($sites);
        $routes = $records->where('localStatus', 'route_configured')->count();

        return [
            'nativeRoutes' => $routes, 'managedSites' => count($sites) - $routes,
            'phpVersions' => $records->pluck('php')->filter()->unique()->sort()->values()->all(),
            'mysqlDatabases' => $records->where('database', 'mysql')->count(),
            'wordpressSites' => $records->where('wordpress', true)->count(),
        ];
    }
}
