<?php

namespace App\Http\Controllers;

use App\Models\Site;
use App\Services\Hosting;
use DomainException;
use Illuminate\Http\Request;

class SiteController
{
    public function __construct(private Hosting $host) {}

    public function index(Request $request)
    {
        $catalogue = Site::with('batch')->get()->keyBy('domain');
        $domains = collect($this->host->domains())->merge($catalogue->keys())->unique()->sort();
        $query = trim($request->string('q')->toString());
        $rows = [];
        foreach ($domains as $domain) {
            if (! str_contains($domain, strtolower($query))) {
                continue;
            }
            $site = $catalogue->get($domain);
            $state = $this->host->receipt($domain);
            $rows[] = [
                'domain' => $domain, 'state' => $state,
                'source' => $site?->batch->document['source'] ?? $state['migration']['platform'] ?? 'Local',
                'php' => $site?->requested_php,
            ];
        }

        return view('sites', ['rows' => $rows, 'query' => $query, 'total' => $domains->count()]);
    }

    private function lookup(string $domain): array
    {
        $domain = $this->host->domain($domain);
        $site = Site::with('batch')->find($domain);
        $state = $this->host->receipt($domain);
        abort_unless($site || $state, 404);

        return [$domain, $site, $state];
    }

    public function show(string $domain)
    {
        [$domain, $site, $state] = $this->lookup($domain);

        return view('site', compact('domain', 'site', 'state'));
    }

    public function action(Request $request, string $domain)
    {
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
}
