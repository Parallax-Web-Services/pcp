<?php

namespace App\Services;

use App\Models\Operator;
use App\Models\Site;
use App\Models\SiteArchive;
use DomainException;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\RateLimiter;
use Illuminate\Validation\ValidationException;

final class McpInventory
{
    public function __construct(
        private Hosting $host,
        private NativeHosting $native,
        private SiteDomains $names,
        private NodeDirectory $directory,
        private SiteDns $dns,
        private FleetInventory $fleet,
    ) {}

    public function call(Operator $user, string $tool, array $arguments, ?array $allowedSites = null): array
    {
        if (! $user->is_active) {
            throw new DomainException('Access denied.');
        }
        $allowed = match ($tool) {
            'pcp_list_sites' => ['query', 'limit', 'offset'],
            'pcp_get_site' => ['domain'],
            'pcp_check_destination' => ['domain', 'refresh'],
            'pcp_list_servers', 'pcp_fleet_overview' => [],
            default => throw new DomainException('Unknown tool.'),
        };
        if (array_diff(array_keys($arguments), $allowed)) {
            throw new DomainException('Unexpected tool arguments.');
        }
        if ($tool === 'pcp_list_servers' || $tool === 'pcp_fleet_overview') {
            if (! $user->is_staff || $allowedSites !== null) {
                throw new DomainException('Access denied.');
            }

            $inventory = $this->servers();
            return $tool === 'pcp_list_servers'
                ? $inventory
                : $this->fleet->overview($inventory['servers'], $this->visibleSites($user));
        }
        if ($tool === 'pcp_list_sites') {
            return $this->sites($user, $arguments, $allowedSites);
        }
        if (array_key_exists('refresh', $arguments) && ! is_bool($arguments['refresh'])) {
            throw new DomainException('Refresh must be true or false.');
        }

        $domain = $arguments['domain'] ?? null;
        if (! is_string($domain) || strlen($domain) > 254) {
            throw new DomainException('Enter a valid site domain.');
        }
        try {
            $domain = $this->names->hostname($domain, 'domain');
        } catch (ValidationException) {
            throw new DomainException('Enter a valid site domain.');
        }
        foreach ($this->visibleSites($user, $allowedSites) as $key => $site) {
            if (! in_array($domain, $site['domains'], true)) {
                continue;
            }
            if ($tool === 'pcp_check_destination') {
                $refresh = $arguments['refresh'] ?? false;
                if ($refresh && ! RateLimiter::attempt('mcp-destination:'.$user->id, 10, fn () => true, 60)) {
                    throw new DomainException('Too many destination refreshes. Try again in a minute.');
                }
                return $this->check($domain, $site['primary'], $user->is_staff, $refresh);
            }
            $target = $this->directory->target($domain);
            if (! $user->is_staff) {
                unset($target['node']);
            }

            return $this->summary($key, $site, $user->is_staff) + [
                'domain' => $domain, 'aliases' => array_slice($site['domains'], 1), 'destination' => $target,
            ];
        }

        throw new DomainException('Site not found.');
    }

    private function sites(Operator $user, array $arguments, ?array $allowedSites): array
    {
        $arguments += ['query' => '', 'limit' => 50, 'offset' => 0];
        ['query' => $query, 'limit' => $limit, 'offset' => $offset] = $arguments;
        if (! is_string($query) || mb_strlen($query) > 253 || ! is_int($limit) || $limit < 1 || $limit > 100
            || ! is_int($offset) || $offset < 0 || $offset > 100000) {
            throw new DomainException('Use a domain search, a limit from 1 to 100 and an offset from 0 to 100000.');
        }
        $query = strtolower(trim($query));
        $matches = collect($this->visibleSites($user, $allowedSites))
            ->filter(fn ($group) => str_contains(implode(' ', $group['domains']), $query))
            ->sortBy('primary');
        $sites = $matches->slice($offset, $limit)
            ->map(fn ($group, $key) => $this->summary($key, $group))->values()->all();

        return ['total' => $matches->count(), 'limit' => $limit, 'offset' => $offset, 'sites' => $sites];
    }

    /** Resolve grants against stable host keys before matching any public name. */
    public function visibleSites(Operator $user, ?array $allowedSites = null): array
    {
        if (! $user->is_active) {
            throw new DomainException('Access denied.');
        }
        $grants = $allowedSites;
        if (! $user->is_staff) {
            $client = $user->client()->first();
            if (! $client || $client->temporary_until !== null) {
                throw new DomainException('Access denied.');
            }
            $grants = $grants === null ? ($client->hosting ?? []) : array_intersect($grants, $client->hosting ?? []);
        }
        if ($grants === []) {
            return [];
        }
        try {
            $hosts = $this->native->enabled() ? $this->native->domains($user->id) : $this->host->domains();
        } catch (DomainException) {
            throw new DomainException('Host inventory unavailable.');
        }
        $catalog = Site::get(['domain', 'aliases', 'requested_php'])->keyBy('domain');
        $archived = SiteArchive::withTrashed()->pluck('domain')->all();
        $keys = array_unique([...$hosts, ...$catalog->keys()]);
        // A legacy imported alias may itself be a separate hosting record, even an archived one.
        $owners = array_combine([...$keys, ...$archived], [...$keys, ...$archived])
            + DB::table('site_domains')->pluck('site', 'hostname')->all();
        // Resolve duplicate legacy aliases before filtering by grants. Scoping cannot disambiguate a name.
        $legacy = [];
        foreach ($catalog as $record) {
            foreach ($record->aliases ?? [] as $alias) {
                $legacy[$alias] = ($legacy[$alias] ?? $record->domain) === $record->domain ? $record->domain : false;
            }
        }
        $owners += $legacy;
        $visible = array_diff($grants === null ? $keys : array_intersect($keys, $grants), $archived);
        $configured = array_fill_keys($hosts, true);
        $inventory = [];
        foreach ($this->names->groups($visible) as $key => $group) {
            $domains = array_values(array_filter($group['domains'], fn ($name) => ($owners[$name] ?? $key) === $key));
            if (! in_array($group['primary'], $domains, true)) {
                continue;
            }
            $inventory[$key] = [
                'primary' => $group['primary'], 'domains' => $domains, 'configured' => isset($configured[$key]),
                'php' => $catalog->get($key)?->requested_php,
            ];
        }

        return $inventory;
    }

    private function summary(string $key, array $site, bool $operatorDetail = false): array
    {
        $domains = SiteDomains::indexDomains($site['domains'], $site['primary']);
        $php = $site['php'];
        if ($this->native->enabled()) {
            $status = $site['configured'] ? 'route_configured' : 'awaiting_route';
        } else {
            $receipt = $site['configured'] ? $this->host->receipt($key) : null;
            $status = ! $receipt ? 'directory' : (empty($receipt['active']) ? 'prepared' : 'deployed');
            $php = $receipt['php'] ?? $php;
        }

        $summary = [
            'primary' => $site['primary'], 'domainCount' => count($domains), 'indexDomains' => $domains,
            'localStatus' => $status, 'php' => $php ?: null,
        ];
        if ($operatorDetail && ! empty($receipt)) {
            $release = static fn ($sha) => is_string($sha) && preg_match('/^(?:[0-9a-f]{40}|[0-9a-f]{64})$/D', $sha);
            $job = static fn ($name) => is_string($name) && preg_match('/^[a-zA-Z0-9_-]{1,32}$/D', $name);
            $summary['activeRelease'] = $release($receipt['active'] ?? null) ? $receipt['active'] : null;
            $summary['releases'] = array_values(array_filter(array_column($receipt['releases'] ?? [], 'sha'), $release));
            $summary['scheduledJobs'] = array_values(array_filter(array_column($receipt['schedules'] ?? [], 'name'), $job));
        }

        return $summary;
    }

    private function check(string $domain, string $primary, bool $staff, bool $refresh): array
    {
        $result = $this->dns->check($domain, $refresh);
        $raw = $result['destination'] ?? [];
        $destination = [
            'status' => $raw['status'] ?? $result['state'],
            'displayStatus' => $raw['displayStatus'] ?? $result['state'],
            'https' => array_map(fn ($probe) => array_intersect_key($probe, array_flip([
                'address', 'code', 'error', 'location', 'redacted', 'title', 'certificateExpiresAt',
            ])), $raw['https'] ?? []),
        ];
        if ($staff) {
            $destination += array_key_exists('node', $raw)
                ? array_intersect_key($raw, array_flip(['node', 'redirect', 'title']))
                : $this->directory->target($domain);
            $destination['matches'] = $raw['matches'] ?? [];
            $destination['expected'] = $raw['expected'] ?? [];
            $destination['shared'] = $raw['shared'] ?? false;
        }
        $destination['confidence'] = $raw['confidence'] ?? 'unknown';

        return [
            'domain' => $domain, 'primary' => $primary, 'state' => $result['state'],
            'addresses' => $result['addresses'] ?? [], 'checkedAt' => $result['checkedAt'] ?? null,
            'cached' => $result['cached'] ?? false, 'ageSeconds' => $result['ageSeconds'] ?? null,
            'freshnessSeconds' => $result['freshnessSeconds'] ?? null,
            'destination' => $destination,
        ];
    }

    private function servers(): array
    {
        $nodes = $this->directory->nodes();
        if ($nodes === null) {
            throw new DomainException('Server directory unavailable.');
        }
        $providers = $this->directory->follower() ? [] : DB::table('cloud_nodes')->pluck('provider', 'hostname')->all();
        $local = $this->directory->local();
        $servers = [];
        foreach ($nodes as $hostname => $addresses) {
            $servers[] = [
                'hostname' => $hostname, 'addresses' => $addresses,
                'provider' => $providers[$hostname] ?? null, 'local' => $hostname === $local,
            ];
        }

        return ['total' => count($servers), 'servers' => $servers];
    }
}
