<?php

namespace App\Http\Middleware;

use App\Services\Hosting;
use Closure;
use Illuminate\Http\Request;

class AssignedSite
{
    public function handle(Request $request, Closure $next)
    {
        $user = $request->user();
        if (! $user->is_staff) {
            $domain = app(Hosting::class)->domain($request->route('domain'));
            abort_unless(in_array($domain, $user->client->hosting, true), 404);
        }

        return $next($request);
    }
}
