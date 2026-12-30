<?php

namespace App\Services;

use App\Models\Site;
use App\Models\SiteArchive;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\ValidationException;

class SiteDomains
{
    /** Keep the chosen primary and count its www and bare forms only once in lists. */
    public static function indexDomains(array $domains, ?string $primary): array
    {
        return array_values(array_filter($domains, static fn (string $name) =>
            $name === $primary || (! str_starts_with(strtolower($name), 'www.') && 'www.'.$name !== $primary)
        ));
    }

    /** Site keys are stable across public name changes, including for host-only sites. */
    public function groups(iterable $sites): array
    {
        $keys = collect($sites)->unique()->values();
        $catalog = Site::whereIn('domain', $keys)->get(['domain', 'aliases'])->keyBy('domain');
        $linked = DB::table('site_domains')->whereIn('site', $keys)->orderBy('hostname')->get()->groupBy('site');
        $result = [];
        foreach ($keys as $key) {
            $rows = $linked->get($key, collect());
            $primary = $rows->firstWhere('is_primary', 1)?->hostname ?? $key;
            $domains = array_values(array_unique([
                $primary, $key, ...($catalog->get($key)?->aliases ?? []), ...$rows->pluck('hostname')->all(),
            ]));
            $result[$key] = [
                'primary' => $primary, 'aliases' => array_slice($domains, 1), 'domains' => $domains,
                'indexDomains' => self::indexDomains($domains, $primary),
            ];
        }

        return $result;
    }

    public function group(string $site): array
    {
        return $this->groups([$site])[$site];
    }

    public function hostname(string $value, string $field): string
    {
        $name = strtolower(trim($value));
        if (str_ends_with($name, '.')) {
            $name = substr($name, 0, -1);
        }
        if (strlen($name) > 253 || ! preg_match('/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$/D', $name)) {
            throw ValidationException::withMessages([$field => 'Enter a domain such as example.org without a protocol, port or path.']);
        }

        return $name;
    }

    /** Call inside the write transaction, after collecting the host inventory. */
    public function reserved(array $configured, string $panel, ?string $exceptSite = null): array
    {
        $links = DB::table('site_domains');
        if ($exceptSite !== null) {
            $links->where('site', '!=', $exceptSite);
        }
        $taken = array_fill_keys(array_filter([
            ...$configured, ...SiteArchive::pluck('domain'), ...$links->pluck('hostname'),
            config('pcp.hostname'), $panel,
        ]), true);
        foreach (Site::select('domain', 'aliases')->cursor() as $site) {
            if ($site->domain === $exceptSite) {
                continue;
            }
            foreach ([$site->domain, ...($site->aliases ?? [])] as $name) {
                $taken[strtolower(rtrim($name, '.'))] = true;
            }
        }

        return $taken;
    }
}
