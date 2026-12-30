<?php

namespace App\Http\Controllers;

use App\Models\Client;
use App\Models\Site;
use App\Models\SiteArchive;
use App\Services\Hosting;
use App\Services\NativeHosting;
use DomainException;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\ValidationException;

class SiteArchiveController
{
    public function __construct(private Hosting $host, private NativeHosting $native) {}

    public function index(Request $request)
    {
        $query = trim($request->string('q')->toString());
        $archives = SiteArchive::with(['site', 'operator'])->latest('archived_at')->orderBy('domain')->get();
        $total = $archives->count();
        if ($query !== '') {
            $archives = $archives->filter(fn ($item) => str_contains(
                strtolower(implode(' ', [$item->domain, ...($item->site?->aliases ?? [])])), strtolower($query)
            ));
        }

        return view('archives', compact('archives', 'total', 'query'));
    }

    private function known(Request $request, string $domain): bool
    {
        if (Site::whereKey($domain)->exists()) {
            return true;
        }
        try {
            return $this->native->enabled()
                ? in_array($domain, $this->native->domains($request->user()->id), true)
                : $this->host->receipt($domain) !== null;
        } catch (DomainException $error) {
            throw ValidationException::withMessages(['host' => $error->getMessage()]);
        }
    }

    public function store(Request $request, string $domain)
    {
        $domain = $this->host->domain($domain);
        abort_unless($this->known($request, $domain), 404);
        DB::transaction(function () use ($request, $domain) {
            abort_if(SiteArchive::withTrashed()->where('domain', $domain)->exists(), 409);
            $archive = new SiteArchive;
            $archive->domain = $domain;
            $archive->archived_at = now();
            $archive->archived_by = $request->user()->id;
            $archive->save();
        });

        return to_route('sites.index')->with('status', "$domain was archived. Hosting is unchanged.");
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
            foreach (Client::whereJsonContains('hosting', $domain)->get() as $client) {
                $client->hosting = array_values(array_diff($client->hosting, [$domain]));
                $client->save();
            }
            Site::whereKey($domain)->delete();
            $item->delete();
        });

        return to_route('sites.archived')->with('status', "$domain was deleted from PCP. Hosting is unchanged.");
    }
}
