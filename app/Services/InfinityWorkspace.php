<?php

namespace App\Services;

use App\Models\ImportBatch;
use App\Models\Site;
use Illuminate\Support\Collection;
use Illuminate\Support\Facades\DB;
use Parallax\Infinity\Edition;

class InfinityWorkspace
{
    private ?Collection $sites = null;

    private ?array $domainIndex = null;

    public function allowed(): bool
    {
        if (! config('infinity.enabled') || ! auth()->check()
            || auth()->user()->username !== config('infinity.operator')) {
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
            ->get(['s.name', 's.slug', 's.version', 's.published_version', 'd.host', 'd.canonical']);

        return $this->sites = $rows->groupBy('slug')->map(fn ($group) => [
            'slug' => $group->first()->slug, 'name' => $group->first()->name,
            'version' => $group->first()->version, 'published' => $group->first()->published_version,
            'primary' => $group->firstWhere('canonical', 1)?->host,
            'domains' => $group->pluck('host')->filter()->values()->all(),
        ]);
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
        foreach (Site::all(['domain', 'aliases']) as $site) {
            if ($match = $this->match($site->domain, $site->aliases ?? [])) {
                $links[$match['slug']]['hosting'] = ['url' => route('sites.show', $site->domain), 'name' => $site->domain];
            }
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
