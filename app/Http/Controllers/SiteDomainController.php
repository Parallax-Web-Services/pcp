<?php

namespace App\Http\Controllers;

use App\Models\Site;
use App\Models\SiteArchive;
use App\Services\Hosting;
use App\Services\NativeHosting;
use App\Services\SiteDomains;
use DomainException;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\ValidationException;

class SiteDomainController
{
    public function update(Request $request, string $domain, Hosting $host, NativeHosting $native, SiteDomains $names)
    {
        $domain = $host->domain($domain);
        $data = $request->validate([
            'operation' => 'required|in:add,primary,remove',
            'hostname' => 'required|string|max:254',
        ]);
        $name = $names->hostname($data['hostname'], 'hostname');
        try {
            $configured = $native->enabled() ? $native->domains($request->user()->id) : $host->domains();
        } catch (DomainException) {
            abort(503, 'The host inventory is unavailable.');
        }

        $primary = DB::transaction(function () use ($data, $domain, $name, $configured, $request, $names) {
            $site = Site::find($domain);
            abort_unless($site || in_array($domain, $configured, true), 404);
            abort_if(SiteArchive::withTrashed()->where('domain', $domain)->exists(), 404);
            \App\Models\SiteLaunch::beforeChange($domain);
            $group = $names->group($domain);
            $links = DB::table('site_domains')->where('site', $domain);
            $operation = $data['operation'];
            if ($operation !== 'add') {
                abort_unless(in_array($name, $group['domains'], true), 404);
            }
            // An imported alias might also be a separate hosting record.
            if ($operation === 'add' || ($operation === 'primary' && $name !== $domain)) {
                $reserved = $names->reserved($configured, $request->getHost(), $operation === 'primary' ? $domain : null);
                if (isset($reserved[$name]) || SiteArchive::onlyTrashed()->where('domain', $name)->exists()) {
                    throw ValidationException::withMessages(['hostname' => "$name is already in use or reserved."]);
                }
            }
            if ($operation === 'add') {
                DB::table('site_domains')->insert(['site' => $domain, 'hostname' => $name]);
            } elseif ($operation === 'primary') {
                $links->update(['is_primary' => false]);
                if ($name !== $domain) {
                    DB::table('site_domains')->updateOrInsert(['site' => $domain, 'hostname' => $name], ['is_primary' => true]);
                }
            } else {
                if ($name === $domain || $name === $group['primary']) {
                    throw ValidationException::withMessages(['hostname' => 'Keep the primary domain and original hosting name attached.']);
                }
                if ($site && in_array($name, $site->aliases ?? [], true)) {
                    $site->aliases = array_values(array_diff($site->aliases, [$name]));
                    $site->updated_at = now();
                    $site->save();
                }
                $links->where('hostname', $name)->delete();
                if (! isset($names->reserved($configured, $request->getHost())[$name])) {
                    DB::table('site_destinations')->where('domain', $name)->delete();
                }
            }

            return $names->group($domain)['primary'];
        });

        $message = match ($data['operation']) {
            'primary' => "$primary is now the primary domain.",
            'add' => "$name was added to $primary.",
            'remove' => "$name was removed from $primary.",
        };

        return to_route('sites.show', [$primary, 'tab' => 'domains'])->with('status', $message.' DNS and public routing are unchanged.');
    }
}
