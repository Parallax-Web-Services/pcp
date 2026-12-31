<?php

namespace App\Http\Controllers;

use App\Models\Client;
use App\Models\Site;
use App\Models\SiteArchive;
use App\Services\Hosting;
use App\Services\InfinityWorkspace;
use App\Services\NativeHosting;
use App\Services\SiteDomains;
use App\Services\SiteLaunches;
use DomainException;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\ValidationException;

class AddSiteController
{
    public function create(Request $request, NativeHosting $native, InfinityWorkspace $workspace, SiteLaunches $launches)
    {
        $draft = null;
        if ($request->filled('draft')) {
            $draft = $workspace->sites()->get($request->string('draft')->toString());
            abort_unless($draft, 404);
        }

        $client = $request->validate(['client' => 'nullable|integer|exists:pcp_clients,user_id']);

        return view('site-create', [
            'draft' => $draft, 'nativeMode' => $native->enabled(), 'selectedClient' => $client['client'] ?? null,
            'canLaunch' => $launches->available(),
            'clients' => Client::with('user')->orderBy('name')->get(),
        ]);
    }

    public function store(Request $request, Hosting $host, NativeHosting $native, SiteDomains $names, SiteLaunches $launches)
    {
        $data = $request->validate([
            'client' => 'nullable|integer|exists:pcp_clients,user_id',
            'domain' => ['required', 'string', 'max:254'],
            'aliases' => ['nullable', 'string', 'max:8192'],
            'setup' => 'nullable|in:directory,private,public',
            'webroot' => 'nullable|in:public,public_html,httpdocs',
        ]);
        $setup = $data['setup'] ?? 'directory';
        if (($native->enabled() && $setup !== 'directory') || ($setup === 'public' && ! $launches->available())) {
            return back()->withInput()->withErrors(['setup' => 'This host does not support the selected setup.']);
        }
        $domain = $names->hostname($data['domain'], 'domain');
        $aliases = [];
        foreach (preg_split('/[\s,]+/', $data['aliases'] ?? '', -1, PREG_SPLIT_NO_EMPTY) as $alias) {
            $name = $names->hostname($alias, 'aliases');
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

        DB::transaction(function () use ($domain, $aliases, $configured, $request, $names, $data) {
            // An explicit Add site can reconnect a previously removed host without its old grants.
            $deleted = SiteArchive::onlyTrashed()->where('domain', $domain)->first();
            if ($deleted) {
                $configured = array_diff($configured, [$domain]);
            }
            $reserved = $names->reserved($configured, $request->getHost());
            foreach (SiteArchive::onlyTrashed()->whereIn('domain', $aliases)->pluck('domain') as $removed) {
                $reserved[$removed] = true;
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
            if (isset($data['client'])) {
                $client = Client::lockForUpdate()->findOrFail($data['client']);
                $client->hosting = array_values(array_unique([...$client->hosting, $domain]));
                $client->save();
            }
        });

        if ($setup === 'directory') {
            return to_route('sites.show', $domain)->with('status', "$domain was added to Sites. Hosting and DNS are unchanged.");
        }
        try {
            $launches->prepare($domain, $data['webroot'] ?? 'public');
            if ($setup === 'public') {
                $launches->start($domain, $request->user()->id);
            }
        } catch (DomainException $error) {
            return to_route('sites.show', $domain)->withErrors(['setup' => "Site added. ".$error->getMessage()]);
        }

        return to_route('sites.show', $domain)->with('status', $setup === 'public'
            ? 'Private hosting is ready. Deploy your site and add the DNS records below.'
            : 'Private hosting is ready. Deploy your first release from GitHub or the file manager.');
    }
}
