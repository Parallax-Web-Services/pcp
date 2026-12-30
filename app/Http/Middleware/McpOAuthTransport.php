<?php

namespace App\Http\Middleware;

use Closure;
use Illuminate\Http\Request;
use Symfony\Component\HttpFoundation\Response;

class McpOAuthTransport
{
    public function handle(Request $request, Closure $next): Response
    {
        if (! $request->isSecure() && ! (app()->isLocal() && in_array($request->getHost(), ['localhost', '127.0.0.1'], true)
            && in_array($request->ip(), ['127.0.0.1', '::1'], true))) {
            return response()->json(['error' => 'invalid_request', 'error_description' => 'Use HTTPS.'], 400);
        }

        $response = $next($request);
        $response->headers->set('Cache-Control', 'private, no-store');
        $response->headers->set('Pragma', 'no-cache');
        $response->headers->set('X-Content-Type-Options', 'nosniff');

        return $response;
    }
}
