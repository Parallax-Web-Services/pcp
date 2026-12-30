<?php

namespace App\Http\Middleware;

use App\Models\McpToken;
use Closure;
use Illuminate\Http\Request;
use Symfony\Component\HttpFoundation\Response;

final class McpAccess
{
    public function handle(Request $request, Closure $next): Response
    {
        $loopback = app()->isLocal() && in_array($request->getHost(), ['localhost', '127.0.0.1'], true)
            && in_array($request->ip(), ['127.0.0.1', '::1'], true);
        if (! $request->isSecure() && ! $loopback) {
            return response()->json(['error' => 'HTTPS required.'], 403);
        }

        $origin = $request->headers->get('Origin');
        if ($origin !== null && $origin !== $request->getSchemeAndHttpHost()) {
            return response()->json(['error' => 'Origin not allowed.'], 403);
        }
        if (! $request->isMethod('POST')) {
            return response('', 405, ['Allow' => 'POST']);
        }
        $token = McpToken::authenticate((string) $request->bearerToken());
        if (! $token) {
            return response()->json(['error' => 'A valid panel token is required.'], 401,
                ['WWW-Authenticate' => 'Bearer realm="mcp"']);
        }
        if (! $request->isJson()) {
            return response()->json(['error' => 'Expected application/json.'], 415);
        }
        if (strlen($request->getContent()) > 65536) {
            return response()->json(['error' => 'Request too large.'], 413);
        }
        config(['mcp.allowed_origins' => [$request->getSchemeAndHttpHost()]]);
        $request->setUserResolver(fn () => $token->user);

        return $next($request);
    }
}
