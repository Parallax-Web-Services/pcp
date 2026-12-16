<?php

namespace App\Http\Middleware;

use Closure;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Auth;
use Symfony\Component\HttpFoundation\Response;

class OperatorOnly
{
    public function handle(Request $request, Closure $next): Response
    {
        $user = $request->user();
        if (! $user || ! $user->is_staff || ! $user->is_active) {
            Auth::logout();
            $request->session()->invalidate();
            abort(403);
        }

        return $next($request);
    }
}
