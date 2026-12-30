<?php

namespace App\Services;

use App\Models\ImportBatch;
use App\Models\Site;
use App\Models\SiteArchive;
use Illuminate\Support\Collection;
use Illuminate\Support\Facades\DB;
use Parallax\Infinity\Edition;

class InfinityWorkspace
{
    private ?Collection $sites = null;

    private ?array $domainIndex = null;

    public function allowed(): bool
    {
        $user = auth()->user();
        if (! config('infinity.enabled') || ! $user?->is_active || ! config('infinity.operator')) {
            return false;
        }
        if ($user->is_staff ? $user->username !== config('infinity.operator')
            : (! $user->client?->builders || $user->client->temporary_until)) {
            return false;
        }
        $team = config('infinity.team');
        $url = config('infinity.public_url');
        $local = app()->isLocal() && in_array(request()->getHost(), ['localhost', '127.0.0.1'], true)
            && in_array(request()->server('REMOTE_ADDR'), ['127.0.0.1', '::1'], true);

        return (($local && $team === 'local') || preg_match('/^nexus:[1-9][0-9]*$/D', (string) $team))
            && is_string($url) && filter_var($url, FILTER_VALIDATE_URL)
            && (parse_url($url, PHP_URL_SCHEME) === 'https' ||
                ($local && preg_match('~^http://(?:127\.0\.0\.1|localhost):[0-9]+/?$~D', $url)));
    }

    public function sites(): Collection
    {
        if (! $this->allowed()) {
            return collect();
        }
        if ($this->sites !== null) {
            return $this->sites;
        }
        $rows = DB::connection('infinity')->table('infinity_sites as s')
            ->leftJoin('infinity_domains as d', 's.id', '=', 'd.site_id')
            ->where('s.team', config('infinity.team'))->where('s.edition', app(Edition::class)->id())
            ->orderBy('s.name')->orderByDesc('d.canonical')->orderBy('d.host')
            ->get(['s.id', 's.team', 's.edition', 's.name', 's.slug', 's.version', 's.published_version', 'd.host', 'd.canonical']);

        $user = auth()->user();
        $sites = $rows->groupBy('slug')->map(fn ($group) => [
            'id' => $group->first()->id,
            'grant' => implode('/', [$group->first()->team, $group->first()->edition, $group->first()->id, $group->first()->slug]),
            'slug' => $group->first()->slug, 'name' => $group->first()->name,
            'version' => $group->first()->version, 'published' => $group->first()->published_version,
            'primary' => $group->firstWhere('canonical', 1)?->host,
            'domains' => $group->pluck('host')->filter()->values()->all(),
        ])->map(fn ($site) => $site + ['indexDomains' => SiteDomains::indexDomains($site['domains'], $site['primary'])]);

        return $this->sites = $user->is_staff ? $sites : $sites->whereInStrict('grant', $user->client->builders);
    }

    public function match(string $domain, array $aliases = []): ?array
    {
        if ($this->domainIndex === null) {
            $this->domainIndex = [];
            foreach ($this->sites() as $site) {
                foreach ($site['domains'] as $host) {
                    $this->domainIndex[$host] = $site['slug'];
                }
            }
        }
        $slug = null;
        foreach ([$domain, ...$aliases] as $name) {
            $candidate = $this->domainIndex[strtolower(rtrim($name, '.'))] ?? null;
            // Never choose between two sites by alias order.
            if ($candidate !== null && $slug !== null && $candidate !== $slug) {
                return null;
            }
            $slug = $candidate ?? $slug;
        }

        return $slug === null ? null : $this->sites()->get($slug);
    }

    public function hostingLinks(): array
    {
        $links = [];
        if ($this->sites()->isEmpty()) {
            return $links;
        }
        $user = auth()->user();
        $keys = Site::pluck('domain');
        if (! app(NativeHosting::class)->enabled()) {
            $keys = $keys->merge(app(Hosting::class)->domains());
        }
        if (! $user->is_staff) {
            $keys = $keys->intersect($user->client->hosting);
        }
        $keys = $keys->diff(SiteArchive::withTrashed()->pluck('domain'));
        foreach (app(SiteDomains::class)->groups($keys) as $key => $names) {
            if ($match = $this->match($key, $names['domains'])) {
                $primary = $names['primary'];
                $links[$match['slug']]['hosting'] = ['url' => route('sites.show', $primary), 'name' => $primary];
            }
        }
        if (! $user->is_staff) {
            return $links;
        }
        // A replacement site can be designed while the source is still under review.
        foreach (ImportBatch::latest('created_at')->cursor() as $batch) {
            $document = $batch->document;
            if (! isset($document['sourceServer'])) {
                continue;
            }
            foreach ($document['sites'] as $row) {
                if ($match = $this->match($row['domain'], $row['aliases'] ?? [])) {
                    $links[$match['slug']]['review'] ??= [
                        'url' => route('imports.show', [$batch, 'site' => $row['domain']]),
                        'name' => $row['domain'], 'server' => $document['sourceServer'],
                    ];
                }
            }
        }

        return $links;
    }
}
