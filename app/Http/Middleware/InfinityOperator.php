<?php

namespace App\Http\Middleware;

use App\Services\InfinityWorkspace;
use App\Services\PanelBrand;
use Closure;
use Illuminate\Http\Request;

class InfinityOperator
{
    public function handle(Request $request, Closure $next)
    {
        $workspace = app(InfinityWorkspace::class);
        abort_unless($workspace->allowed(), 403);
        $user = $request->user();
        $identity = [
            'user' => $user->username,
            'domainOperator' => $user->is_staff,
            'panelHost' => config('pcp.hostname'),
            'teams' => [config('infinity.team') => [
                'role' => $user->is_staff ? 'admin' : 'publisher',
                'name' => $user->is_staff ? app(PanelBrand::class)->name : $user->client->name,
            ]],
        ];
        if (! $user->is_staff) {
            abort_if($request->routeIs('infinity.create') || $request->boolean('new'), 403);
            $sites = $workspace->sites();
            $slug = $request->route('site');
            abort_if($slug !== null && ! $sites->has($slug), 404);
            $identity['siteIds'] = $sites->pluck('id')->all();
        }
        $request->attributes->set('identity', $identity);
        if ($request->routeIs('infinity.preview', 'infinity.release')) {
            $request->attributes->set('preview_nonce', base64_encode(random_bytes(20)));
        }

        return $next($request);
    }
}
