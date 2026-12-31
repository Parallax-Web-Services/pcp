<?php

namespace App\Http\Controllers;

use App\Models\Client;
use App\Models\McpToken;
use App\Models\Site;
use App\Models\SiteArchive;
use App\Services\GitHubDeployments;
use App\Services\Hosting;
use App\Services\NativeHosting;
use App\Services\PanelBrand;
use App\Services\SiteDomains;
use DomainException;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;
use Illuminate\Validation\ValidationException;

class SiteArchiveController
{
    public function __construct(private Hosting $host, private NativeHosting $native, private SiteDomains $names) {}

    public function index(Request $request)
    {
        $query = trim($request->string('q')->toString());
        $archives = SiteArchive::with(['site', 'operator'])->latest('archived_at')->orderBy('domain')->get();
        $total = $archives->count();
        $groups = $this->names->groups($archives->pluck('domain'));
        if ($query !== '') {
            $archives = $archives->filter(fn ($item) => str_contains(
                strtolower(implode(' ', $groups[$item->domain]['domains'])), strtolower($query)
            ));
        }

        return view('archives', compact('archives', 'total', 'query', 'groups'));
    }

    private function known(Request $request, string $domain): bool
    {
        try {
            return $this->host->known($domain, $request->user()->id, $this->native);
        } catch (DomainException $error) {
            throw ValidationException::withMessages(['host' => $error->getMessage()]);
        }
    }

    public function store(Request $request, string $domain)
    {
        $domain = $this->host->domain($domain);
        abort_unless($this->known($request, $domain), 404);
        $lock = GitHubDeployments::lock($domain);
        if (! $lock->get()) {
            return to_route('sites.show', $domain)->withErrors(['host' => 'Wait for this deployment to finish before archiving.']);
        }
        try {
            DB::transaction(function () use ($request, $domain) {
                abort_if(SiteArchive::withTrashed()->where('domain', $domain)->exists(), 409);
                \App\Models\SiteLaunch::beforeChange($domain, true);
                $archive = new SiteArchive;
                $archive->domain = $domain;
                $archive->archived_at = now();
                $archive->archived_by = $request->user()->id;
                $archive->save();
                if (Schema::hasTable('github_deployments')) {
                    DB::table('github_deployments')->where('domain', $domain)->update(['automatic' => false]);
                }
                $this->invalidateRequests($domain);
            });
        } finally {
            $lock->release();
        }

        return to_route('sites.index')->with('status', "$domain was archived. Hosting is unchanged.");
    }

    private function invalidateRequests(string $domain): void
    {
        // Older catalogs can serve Sites before the MCP migrations have run.
        if (Schema::hasTable('pcp_mcp_requests')) {
            DB::table('pcp_mcp_requests')->where('site', $domain)->where('state', 'pending')
                ->update(['state' => 'stale', 'updated_at' => now()]);
        }
    }

    public function restore(Request $request, string $domain, SiteArchive $archive)
    {
        $domain = $this->host->domain($domain);
        abort_unless($archive->domain === $domain, 404);
        if (! $this->known($request, $domain)) {
            return to_route('sites.archived')->withErrors(['host' => "Reconnect $domain on the host before restoring it."]);
        }
        $removed = SiteArchive::whereKey($archive->id)->whereNull('deleted_at')->forceDelete();
        abort_unless($removed, 404);

        return to_route('sites.show', $domain)->with('status', "$domain was restored to Sites.");
    }

    public function destroy(Request $request, string $domain, string $archive)
    {
        $domain = $this->host->domain($domain);
        if ($request->input('confirmation') !== $domain) {
            return to_route('sites.show', $domain)->withErrors(['confirmation' => "Type $domain exactly to delete this site."]);
        }
        DB::transaction(function () use ($domain, $archive) {
            // Bind deletion to this specific archive, even if the domain is reused later.
            $item = SiteArchive::where('domain', $domain)->lockForUpdate()->findOrFail($archive);
            if (Schema::hasTable('site_launches')) {
                \App\Models\SiteLaunch::where('domain', $domain)->delete();
            }
            $clients = Client::whereJsonContains('hosting', $domain);
            if (Schema::hasColumn('pcp_clients', 'file_domains')) {
                $clients->orWhereJsonContains('file_domains', $domain);
            }
            foreach ($clients->get() as $client) {
                $client->hosting = array_values(array_diff($client->hosting, [$domain]));
                if ($client->file_domains !== null) {
                    $client->file_domains = array_values(array_diff($client->file_domains, [$domain]));
                }
                $client->save();
            }
            $this->invalidateRequests($domain);
            if (Schema::hasColumn('pcp_mcp_tokens', 'sites')) {
                foreach (McpToken::whereJsonContains('sites', $domain)->lazyById() as $token) {
                    // An empty list grants no sites. Only null grants account-wide access.
                    $token->sites = array_values(array_diff($token->sites, [$domain]));
                    $token->save();
                }
            }
            if (Schema::hasTable('pcp_mcp_oauth_codes')) {
                DB::table('pcp_mcp_oauth_codes')->whereNull('redeemed_at')->whereJsonContains('sites', $domain)->delete();
            }
            DB::table('site_destinations')->whereIn('domain', $this->names->group($domain)['domains'])->delete();
            DB::table('site_domains')->where('site', $domain)->delete();
            if (Schema::hasTable('github_deployments')) {
                DB::table('github_deployments')->where('domain', $domain)->delete();
            }
            Site::whereKey($domain)->delete();
            $item->delete();
        });

        return to_route('sites.archived')->with('status', "$domain was deleted from ".app(PanelBrand::class)->shortName.'. Hosting is unchanged.');
    }
}
