<?php

namespace App\Http\Middleware;

use App\Models\SiteArchive;
use App\Services\Hosting;
use Closure;
use Illuminate\Http\Request;

class AssignedSite
{
    public function handle(Request $request, Closure $next)
    {
        $user = $request->user();
        $domain = app(Hosting::class)->domain($request->route('domain'));
        if (! $user->is_staff) {
            abort_unless(in_array($domain, $user->client->hosting, true), 404);
        }
        $archive = SiteArchive::withTrashed()->where('domain', $domain)->first();
        if ($archive) {
            abort_unless($user->is_staff && ! $archive->trashed() && $request->routeIs('sites.show'), 404);
            $request->attributes->set('siteArchive', $archive);
        }

        return $next($request);
    }
}
