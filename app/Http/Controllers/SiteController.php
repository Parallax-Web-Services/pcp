<?php

namespace App\Http\Controllers;

use App\Models\Site;
use App\Models\SiteArchive;
use App\Services\Hosting;
use App\Services\InfinityWorkspace;
use App\Services\NativeHosting;
use DomainException;
use Illuminate\Http\Request;
use Illuminate\Support\Str;

class SiteController
{
    public function __construct(private Hosting $host, private NativeHosting $native) {}

    public function index(Request $request, InfinityWorkspace $workspace)
    {
        $user = $request->user();
        $grants = $user->is_staff ? null : $user->client->hosting;
        $catalogue = ($user->is_staff ? Site::with('batch') : Site::whereIn('domain', $grants))->get()->keyBy('domain');
        $nativeMode = $this->native->enabled();
        $hostError = null;
        try {
            $hostDomains = $grants === [] ? [] : ($nativeMode ? $this->native->domains($user->id) : $this->host->domains());
            if ($grants !== null) {
                $hostDomains = array_intersect($hostDomains, $grants);
            }
        } catch (DomainException $error) {
            $hostError = $error->getMessage();
            $hostDomains = [];
        }
        $configured = array_fill_keys($hostDomains, true);
        $hidden = SiteArchive::withTrashed()->pluck('deleted_at', 'domain');
        $archiveCount = $user->is_staff ? $hidden->filter(fn ($deleted) => $deleted === null)->count() : 0;
        $domains = collect($hostDomains)->merge($catalogue->keys())->unique()->diff($hidden->keys())->sort();
        $query = trim($request->string('q')->toString());
        $rows = [];
        $linked = [];
        // A linked Infinity project stays in the builder. Don't rediscover it as a draft here.
        foreach ($hidden as $domain => $deleted) {
            if ($builder = $workspace->match($domain, $catalogue->get($domain)?->aliases ?? [])) {
                $linked[] = $builder['slug'];
            }
        }
        $matches = fn (array $terms) => str_contains(strtolower(implode(' ', $terms)), strtolower($query));
        foreach ($domains as $domain) {
            $site = $catalogue->get($domain);
            $builder = $workspace->match($domain, $site?->aliases ?? []);
            if ($builder) {
                $linked[] = $builder['slug'];
            }
            if (! $matches([$domain, ...($site?->aliases ?? []), $builder['name'] ?? '', ...($builder['domains'] ?? [])])) {
                continue;
            }
            $state = $nativeMode ? null : $this->host->receipt($domain);
            $rows[] = [
                'domain' => $domain, 'state' => $state, 'builder' => $builder,
                'source' => $user->is_staff
                    ? ($site?->batch?->document['source'] ?? ($site ? 'Added in PCP' : ($state['migration']['platform'] ?? 'Local')))
                    : 'Managed hosting',
                'php' => $site?->requested_php,
                'configured' => isset($configured[$domain]),
            ];
        }

        // Show builder-only projects without inventing a host receipt or importing a review.
        $drafts = $workspace->sites()->except($linked);
        $total = $domains->count() + $drafts->count();
        $drafts = $drafts->filter(fn ($site) => $matches([$site['name'], ...$site['domains']]));

        return view('sites', [
            'rows' => $rows, 'query' => $query, 'total' => $total, 'drafts' => $drafts,
            'nativeMode' => $nativeMode, 'hostError' => $hostError, 'archiveCount' => $archiveCount,
        ]);
    }

    private function lookup(string $domain): array
    {
        $domain = $this->host->domain($domain);
        $site = Site::find($domain);
        $state = $this->host->receipt($domain);
        abort_unless($site || $state, 404);

        return [$domain, $site, $state];
    }

    public function show(Request $request, string $domain)
    {
        if ($archive = $request->attributes->get('siteArchive')) {
            return view('site-archived', ['archive' => $archive, 'domain' => $archive->domain]);
        }
        if ($this->native->enabled()) {
            return $this->showNative($request, $domain);
        }
        [$domain, $site, $state] = $this->lookup($domain);

        return view('site', compact('domain', 'site', 'state'));
    }

    public function action(Request $request, string $domain)
    {
        abort_if($this->native->enabled(), 404);
        [$domain, $site, $state] = $this->lookup($domain);
        $operation = $request->input('operation');
        try {
            if ($operation === 'prepare' && $site && ! $state) {
                if ($site->requested_php && ! preg_match('/^(?:php[- ]?)?(?:83|8\.3(?:\.\d{1,2})?)$/iD', $site->requested_php)) {
                    throw new DomainException('This site requests a different PHP version. Review runtime compatibility before preparing it.');
                }
                $arguments = ['webroot' => $request->input('webroot', 'public')];
            } elseif ($operation === 'activate' && $state) {
                $release = $request->input('release');
                if (! in_array($release, array_column($state['releases'], 'sha'), true)) {
                    throw new DomainException('Choose an installed release.');
                }
                $arguments = ['release' => $release];
            } elseif ($operation === 'schedule' && ($state['active'] ?? null)) {
                $job = $request->validate(['name' => 'required|string|max:32', 'script' => 'required|string|max:300',
                    'frequency' => 'required|in:1min,5min,hourly,daily,weekly', 'arguments' => 'nullable|string|max:1000']);
                $job['arguments'] = preg_split('/\s+/', trim($job['arguments'] ?? ''), flags: PREG_SPLIT_NO_EMPTY);
                $arguments = ['job' => $job];
            } elseif ($operation === 'disable-job' && in_array($request->input('name'), array_column($state['schedules'] ?? [], 'name'), true)) {
                $arguments = ['name' => $request->input('name')];
            } else {
                throw new DomainException('This action is unavailable for the current site state.');
            }
            $this->host->request($operation, $domain, $arguments);
        } catch (DomainException $e) {
            return to_route('sites.show', $domain)->withErrors(['host' => $e->getMessage()]);
        }

        return to_route('sites.show', $domain)->with('status', 'The host confirmed the operation.');
    }

    private function showNative(Request $request, string $domain)
    {
        $domain = $this->host->domain($domain);
        $site = Site::find($domain);
        $route = null;
        $hostError = null;
        $key = null;
        $retryKey = null;
        try {
            $route = $this->native->inspect($request->user()->id, $domain);
            abort_unless($site || $route['site'] || $route['operation'], 404);
            if ($route['site']) {
                $previous = $request->session()->get('native_retry');
                $retryKey = ($previous['hostname'] ?? null) === $domain ? $previous['key'] : $route['retry_key'];
                $key = $retryKey ?? (string) Str::uuid();
            }
        } catch (DomainException $error) {
            $hostError = $error->getMessage();
        }

        return response()->view(
            'site-native', compact('domain', 'site', 'route', 'key', 'retryKey', 'hostError'), $hostError ? 503 : 200,
        );
    }

    public function activateNative(Request $request, string $domain)
    {
        abort_unless($this->native->enabled(), 404);
        $domain = $this->host->domain($domain);
        $fields = $request->validate(['key' => ['required', 'string', 'regex:/\A[A-Za-z0-9_-]{16,96}\z/']]);
        try {
            $this->native->activate($request->user()->id, $domain, $fields['key']);
        } catch (DomainException $error) {
            return to_route('sites.show', $domain)
                ->with('native_retry', ['hostname' => $domain, 'key' => $fields['key']])
                ->withErrors(['host' => $error->getMessage()]);
        }

        return to_route('sites.show', $domain);
    }
}
