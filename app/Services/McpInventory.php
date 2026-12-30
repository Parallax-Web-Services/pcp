<?php

namespace App\Services;

use App\Models\Operator;
use App\Models\Site;
use App\Models\SiteArchive;
use DomainException;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\ValidationException;

final class McpInventory
{
    public function __construct(
        private Hosting $host,
        private NativeHosting $native,
        private SiteDomains $names,
        private NodeDirectory $directory,
        private SiteDns $dns,
    ) {}

    public function call(Operator $user, string $tool, array $arguments): array
    {
        if (! $user->is_active) {
            throw new DomainException('Access denied.');
        }
        $allowed = match ($tool) {
            'pcp_list_sites' => ['query', 'limit', 'offset'],
            'pcp_get_site', 'pcp_check_destination' => ['domain'],
            'pcp_list_servers' => [],
            default => throw new DomainException('Unknown tool.'),
        };
        if (array_diff(array_keys($arguments), $allowed)) {
            throw new DomainException('Unexpected tool arguments.');
        }
        if ($tool === 'pcp_list_servers') {
            if (! $user->is_staff) {
                throw new DomainException('Access denied.');
            }

            return $this->servers();
        }
        if ($tool === 'pcp_list_sites') {
            return $this->sites($user, $arguments);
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
        foreach ($this->inventory($user) as $key => $site) {
            if (! in_array($domain, $site['domains'], true)) {
                continue;
            }
            if ($tool === 'pcp_check_destination') {
                return $this->check($domain, $site['primary'], $user->is_staff);
            }
            $target = $this->directory->target($site['primary']);
            if (! $user->is_staff) {
                unset($target['node']);
            }

            return $this->summary($key, $site) + ['aliases' => array_slice($site['domains'], 1), 'destination' => $target];
        }

        throw new DomainException('Site not found.');
    }

    private function sites(Operator $user, array $arguments): array
    {
        $arguments += ['query' => '', 'limit' => 50, 'offset' => 0];
        ['query' => $query, 'limit' => $limit, 'offset' => $offset] = $arguments;
        if (! is_string($query) || mb_strlen($query) > 253 || ! is_int($limit) || $limit < 1 || $limit > 100
            || ! is_int($offset) || $offset < 0 || $offset > 100000) {
            throw new DomainException('Use a domain search, a limit from 1 to 100 and an offset from 0 to 100000.');
        }
        $query = strtolower(trim($query));
        $matches = collect($this->inventory($user))
            ->filter(fn ($group) => str_contains(implode(' ', $group['domains']), $query))
            ->sortBy('primary');
        $sites = $matches->slice($offset, $limit)
            ->map(fn ($group, $key) => $this->summary($key, $group))->values()->all();

        return ['total' => $matches->count(), 'limit' => $limit, 'offset' => $offset, 'sites' => $sites];
    }

    /** Resolve grants against stable host keys before matching any public name. */
    private function inventory(Operator $user): array
    {
        $grants = null;
        if (! $user->is_staff) {
            $client = $user->client()->first();
            if (! $client || $client->temporary_until !== null) {
                throw new DomainException('Access denied.');
            }
            $grants = $client->hosting ?? [];
            if (! $grants) {
                return [];
            }
        }
        try {
            $hosts = $this->native->enabled() ? $this->native->domains($user->id) : $this->host->domains();
        } catch (DomainException) {
            throw new DomainException('Host inventory unavailable.');
        }
        $catalog = Site::pluck('requested_php', 'domain')->all();
        $archived = SiteArchive::withTrashed()->pluck('domain')->all();
        $keys = array_unique([...$hosts, ...array_keys($catalog)]);
        // A legacy imported alias may itself be a separate hosting record, even an archived one.
        $owners = array_combine([...$keys, ...$archived], [...$keys, ...$archived])
            + DB::table('site_domains')->pluck('site', 'hostname')->all();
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
                'php' => $catalog[$key] ?? null,
            ];
        }

        return $inventory;
    }

    private function summary(string $key, array $site): array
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

        return [
            'primary' => $site['primary'], 'domainCount' => count($domains), 'indexDomains' => $domains,
            'localStatus' => $status, 'php' => $php ?: null,
        ];
    }

    private function check(string $domain, string $primary, bool $staff): array
    {
        $result = $this->dns->check($domain, false);
        $raw = $result['destination'] ?? [];
        $destination = [
            'status' => $raw['status'] ?? $result['state'],
            'displayStatus' => $raw['displayStatus'] ?? $result['state'],
            'https' => array_map(fn ($probe) => array_intersect_key($probe, array_flip([
                'address', 'code', 'error', 'location', 'redacted', 'title',
            ])), $raw['https'] ?? []),
        ];
        if ($staff) {
            $destination['node'] = $raw['node'] ?? null;
        }

        return [
            'domain' => $domain, 'primary' => $primary, 'state' => $result['state'],
            'addresses' => $result['addresses'] ?? [], 'checkedAt' => $result['checkedAt'] ?? null,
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
