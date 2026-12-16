<?php

namespace App\Http\Middleware;

use Closure;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Auth;

class PanelAccount
{
    public function handle(Request $request, Closure $next)
    {
        $user = $request->user();
        $version = $request->session()->get('client_version');
        if ($user->is_active && $user->is_staff && $version === null) {
            return $next($request);
        }

        $client = $user->client;
        if (! $user->is_active || $user->is_staff || ! $client || $client->expired()
            || $client->session_version !== $version) {
            Auth::logout();
            $request->session()->invalidate();
            abort(403, 'Sign in again to continue.');
        }

        if ($client->temporary_until && ! $request->routeIs('password.*', 'logout')) {
            return to_route('password.edit');
        }

        return $next($request);
    }
}
