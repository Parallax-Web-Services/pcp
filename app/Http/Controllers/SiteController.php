<?php

namespace App\Http\Controllers;

use App\Models\Site;
use App\Models\SiteArchive;
use App\Services\GitHubDeployments;
use App\Services\Hosting;
use App\Services\InfinityWorkspace;
use App\Services\NativeHosting;
use App\Services\NodeDirectory;
use App\Services\PanelBrand;
use App\Services\SiteDns;
use App\Services\SiteDomains;
use DomainException;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Str;
use Illuminate\Validation\ValidationException;

class SiteController
{
    public function __construct(private Hosting $host, private NativeHosting $native, private NodeDirectory $directory, private SiteDomains $names) {}

    private function known(Request $request, string $domain): string
    {
        $domain = $this->host->domain($domain);
        try {
            abort_unless($this->host->known($domain, $request->user()->id, $this->native), 404);
        } catch (DomainException) {
            abort(503, 'Host inventory unavailable.');
        }

        return $domain;
    }

    public function dns(Request $request, string $domain, SiteDns $dns)
    {
        $domain = $this->known($request, $domain);
        $hostname = $request->query('hostname', $domain);
        abort_unless($hostname === $domain || in_array($hostname, $this->names->group($domain)['domains'], true), 404);
        $result = $dns->check($hostname, $request->isMethod('post'));
        if (! $request->user()->is_staff) {
            unset($result['destination']['node'], $result['destination']['matches']);
        }

        return response()->json($result);
    }

    public function destination(Request $request, string $domain)
    {
        $domain = $this->known($request, $domain);
        $hostname = $request->input('hostname', $domain);
        abort_unless(is_string($hostname) && SiteDns::publicName($hostname), 404);
        $fields = $request->validate([
            'node' => ['nullable', 'string', 'max:253'],
            'redirect' => ['nullable', 'string', 'max:512', 'url:https', 'prohibits:title'],
            'title' => ['nullable', 'string', 'max:200'],
        ]);
        $node = $fields['node'] ?? null;
        $redirect = $fields['redirect'] ?? null;
        if ($redirect !== null) {
            $url = parse_url($redirect);
            if (! SiteDns::publicName($url['host'] ?? '') || array_diff(array_keys($url), ['scheme', 'host', 'path'])
                || str_contains($redirect, '\\') || ! preg_match('/^[\x21-\x7e]+$/D', $redirect)) {
                throw ValidationException::withMessages(['redirect' => 'Use an HTTPS hostname and optional path without credentials, port, query or fragment.']);
            }
            $redirect = 'https://'.strtolower($url['host']).($url['path'] ?? '/');
        }
        if ($node !== null && ! isset($this->directory->nodes()[$node])) {
            throw ValidationException::withMessages(['node' => 'Choose a registered cloud hostname.']);
        }
        $primary = DB::transaction(function () use ($domain, $hostname, $node, $redirect, $fields) {
            $group = $this->names->group($domain);
            abort_unless(in_array($hostname, $group['domains'], true), 404);
            abort_if(SiteArchive::withTrashed()->where('domain', $domain)->exists(), 404);
            \App\Models\SiteLaunch::beforeChange($domain);
            DB::table('site_destinations')->updateOrInsert(['domain' => $hostname], [
                'node' => $node, 'redirect' => $redirect, 'title' => $fields['title'] ?? null,
            ]);

            return $group['primary'];
        });

        return to_route('sites.show', $hostname === $primary ? $primary : [$primary, 'tab' => 'domains'])
            ->with('status', "Saved the expected destination for $hostname. Hosting and DNS are unchanged.");
    }

    public function script()
    {
        return response()->file(public_path('workspace.js'), ['Content-Type' => 'text/javascript; charset=UTF-8']);
    }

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
        $groups = $this->names->groups($domains->merge($hidden->keys()));
        $domains = $domains->sortBy(fn ($domain) => $groups[$domain]['primary']);
        $query = trim($request->string('q')->toString());
        $rows = [];
        $linked = [];
        // A linked Infinity project stays in the builder. Don't rediscover it as a draft here.
        foreach ($hidden as $domain => $deleted) {
            if ($builder = $workspace->match($domain, $groups[$domain]['domains'])) {
                $linked[] = $builder['slug'];
            }
        }
        $matches = fn (array $terms) => str_contains(strtolower(implode(' ', $terms)), strtolower($query));
        foreach ($domains as $domain) {
            $site = $catalogue->get($domain);
            $builder = $workspace->match($domain, $groups[$domain]['domains']);
            if ($builder) {
                $linked[] = $builder['slug'];
            }
            if (! $matches([...$groups[$domain]['domains'], $builder['name'] ?? '', ...($builder['domains'] ?? [])])) {
                continue;
            }
            $state = $nativeMode ? null : $this->host->receipt($domain);
            $rows[] = [
                'domain' => $domain, 'names' => $groups[$domain], 'state' => $state, 'builder' => $builder,
                'source' => $user->is_staff
                    ? ($site?->batch?->document['source'] ?? ($site ? 'Added in '.app(PanelBrand::class)->shortName : ($state['migration']['platform'] ?? 'Local')))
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
            return view('site-archived', ['archive' => $archive, 'domain' => $archive->domain, 'names' => $this->names->group($archive->domain)]);
        }
        if ($this->native->enabled()) {
            return $this->showNative($request, $domain);
        }
        [$domain, $site, $state] = $this->lookup($domain);

        $tabs = ['overview' => 'Overview', 'deployments' => 'Deployments'];
        if ($state['active'] ?? false) {
            $tabs['schedules'] = 'Schedules';
        }
        $tabs['backups'] = 'Backups';

        $github = $state && $request->user()->is_staff && $request->query('tab') === 'deployments'
            ? app(GitHubDeployments::class)->connection($domain) : null;

        $canLaunch = $request->user()->is_staff && $state && ! isset($state['wordpressPrefix'])
            && empty($state['migration']) && $request->query('tab', 'overview') === 'overview'
            && app(\App\Services\SiteLaunches::class)->available();
        $launch = $canLaunch ? \App\Models\SiteLaunch::forSite($domain) : null;

        return view('site', compact('domain', 'site', 'state', 'github', 'launch', 'canLaunch') + $this->navigation($request, $tabs));
    }

    private function navigation(Request $request, array $tabs, bool $canArchive = true): array
    {
        $domain = $this->host->domain($request->route('domain'));
        $names = $this->names->group($domain);
        if ($canArchive) {
            $tabs = ['overview' => 'Overview', 'domains' => 'Domains'] + $tabs;
        }
        if ($canArchive && $request->user()->is_staff) {
            $tabs['settings'] = 'Settings';
        }
        $tab = $request->query('tab', 'overview');
        abort_unless(is_string($tab) && isset($tabs[$tab]), 404);

        $settings = [];
        if ($tab === 'settings') {
            $selected = $request->query('hostname', $names['primary']);
            abort_unless(in_array($selected, $names['domains'], true), 404);
            $settings = [
                'selected' => $selected,
                'nodes' => $this->directory->nodes(), 'local' => $this->directory->local(),
                'target' => $this->directory->target($selected),
            ];
        }

        return compact('tabs', 'tab', 'names') + $settings;
    }

    public function action(Request $request, string $domain)
    {
        abort_if($this->native->enabled(), 404);
        [$domain, $site, $state] = $this->lookup($domain);
        $operation = $request->input('operation');
        $destination = match ($operation) {
            'activate' => [$domain, 'tab' => 'deployments'],
            'schedule', 'disable-job' => ($state['active'] ?? false) ? [$domain, 'tab' => 'schedules'] : $domain,
            default => $domain,
        };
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
            return to_route('sites.show', $destination)->withErrors(['host' => $e->getMessage()]);
        }

        return to_route('sites.show', $destination)->with('status', 'The host confirmed the operation.');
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

        $navigation = $this->navigation($request, ['overview' => 'Overview'], $site || ($route['site'] ?? null));
        return response()->view(
            'site-native', compact('domain', 'site', 'route', 'key', 'retryKey', 'hostError') + $navigation, $hostError ? 503 : 200,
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
