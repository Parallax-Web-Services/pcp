<?php

namespace App\Http\Controllers;

use App\Models\Site;
use App\Models\SiteArchive;
use App\Services\Hosting;
use App\Services\InfinityWorkspace;
use App\Services\NativeHosting;
use DomainException;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\ValidationException;

class AddSiteController
{
    public function create(Request $request, NativeHosting $native, InfinityWorkspace $workspace)
    {
        $draft = null;
        if ($request->filled('draft')) {
            $draft = $workspace->sites()->get($request->string('draft')->toString());
            abort_unless($draft, 404);
        }

        return view('site-create', ['draft' => $draft, 'nativeMode' => $native->enabled()]);
    }

    public function store(Request $request, Hosting $host, NativeHosting $native)
    {
        $data = $request->validate([
            'domain' => ['required', 'string', 'max:254'],
            'aliases' => ['nullable', 'string', 'max:8192'],
        ]);
        $domain = $this->hostname($data['domain'], 'domain');
        $aliases = [];
        foreach (preg_split('/[\s,]+/', $data['aliases'] ?? '', -1, PREG_SPLIT_NO_EMPTY) as $alias) {
            $name = $this->hostname($alias, 'aliases');
            if ($name === $domain || in_array($name, $aliases, true)) {
                throw ValidationException::withMessages(['aliases' => "Enter $name only once."]);
            }
            $aliases[] = $name;
        }
        try {
            $configured = $native->enabled() ? $native->domains($request->user()->id) : $host->domains();
        } catch (DomainException $error) {
            return to_route('sites.create')->withInput()->withErrors(['domain' => $error->getMessage()]);
        }

        DB::transaction(function () use ($domain, $aliases, $configured, $request) {
            // An explicit Add site can reconnect a previously removed host without its old grants.
            $deleted = SiteArchive::onlyTrashed()->where('domain', $domain)->first();
            if ($deleted) {
                $configured = array_diff($configured, [$domain]);
            }
            $reserved = array_fill_keys(array_filter([...$configured, ...SiteArchive::pluck('domain'),
                config('pcp.hostname'), $request->getHost()]), true);
            foreach (Site::select('domain', 'aliases')->cursor() as $site) {
                foreach ([$site->domain, ...($site->aliases ?? [])] as $taken) {
                    $reserved[strtolower(rtrim($taken, '.'))] = true;
                }
            }
            foreach ([$domain, ...$aliases] as $name) {
                if (isset($reserved[$name])) {
                    throw ValidationException::withMessages([
                        $name === $domain ? 'domain' : 'aliases' => "$name is already in use. Choose another domain.",
                    ]);
                }
            }
            // A file-only rollout can reach an older catalog before the installer runs migrate.
            // Upgrade just this constraint within the first successful site creation transaction.
            (require database_path('migrations/2026_12_16_000002_allow_direct_sites.php'))->up();
            $site = new Site;
            $site->domain = $domain;
            $site->aliases = $aliases;
            $site->requested_php = '';
            $site->updated_at = now();
            $site->save();
            $deleted?->forceDelete();
        });

        return to_route('sites.show', $domain)->with('status', "$domain was added to Sites. Hosting and DNS are unchanged.");
    }

    private function hostname(string $value, string $field): string
    {
        $name = strtolower(trim($value));
        if (str_ends_with($name, '.')) {
            $name = substr($name, 0, -1);
        }
        // Match siteconfig.check_domain so every entry can reach private hosting.
        if (strlen($name) > 253 || ! preg_match('/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$/D', $name)) {
            throw ValidationException::withMessages([$field => 'Enter a domain such as example.org without a protocol, port or path.']);
        }

        return $name;
    }
}
