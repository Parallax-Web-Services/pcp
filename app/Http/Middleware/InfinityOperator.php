<?php

namespace App\Http\Middleware;

use App\Services\InfinityWorkspace;
use Closure;
use Illuminate\Http\Request;

class InfinityOperator
{
    public function handle(Request $request, Closure $next)
    {
        abort_unless(app(InfinityWorkspace::class)->allowed(), 403);
        $request->attributes->set('identity', [
            'user' => $request->user()->username,
            'teams' => [config('infinity.team') => ['role' => 'admin', 'name' => 'Parallax Control Panel']],
        ]);
        if ($request->routeIs('infinity.preview', 'infinity.release')) {
            $request->attributes->set('preview_nonce', base64_encode(random_bytes(20)));
        }

        return $next($request);
    }
}
