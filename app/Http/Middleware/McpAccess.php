<?php

namespace App\Http\Middleware;

use App\Models\McpToken;
use App\Services\McpAudit;
use Closure;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\ValidationException;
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
            $base = config('pcp.hostname') ? 'https://'.config('pcp.hostname') : $request->getSchemeAndHttpHost();

            return response()->json(['error' => 'A valid panel token is required.'], 401, [
                'WWW-Authenticate' => 'Bearer realm="mcp", resource_metadata="'.$base.'/.well-known/oauth-protected-resource/mcp", scope="mcp:read"',
            ]);
        }
        if (! $request->isJson()) {
            return response()->json(['error' => 'Expected application/json.'], 415);
        }
        if (strlen($request->getContent()) > 65536) {
            return response()->json(['error' => 'Request too large.'], 413);
        }
        config(['mcp.allowed_origins' => [$request->getSchemeAndHttpHost()]]);
        $request->setUserResolver(fn () => $token->user);
        $request->attributes->set('mcpToken', $token);
        // Audit the original JSON-RPC envelope, including calls to tools hidden from this token.
        $body = json_decode($request->getContent(), true);
        if (($body['method'] ?? null) !== 'tools/call') {
            return $next($request);
        }
        $name = $body['params']['name'] ?? null;
        if (! is_string($name) || ! isset($token->permissions()[$name])) {
            $safe = is_string($name) && isset((McpToken::READ + McpToken::GLOBAL + McpToken::ACTIONS)[$name]);
            McpAudit::record($token->user_id, $token->id, $safe ? $name : 'unknown', 'denied');

            return response()->json(['jsonrpc' => '2.0', 'id' => $body['id'] ?? null,
                'error' => ['code' => -32602, 'message' => 'Tool unavailable.']], 400);
        }
        $domain = $body['params']['arguments']['domain'] ?? null;
        $target = is_string($domain) && strlen($domain) <= 253 && filter_var($domain, FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME)
            ? strtolower($domain) : null;
        try {
            $event = McpAudit::begin($token, $name, $target);
        } catch (ValidationException) {
            McpAudit::record($token->user_id, $token->id, $name, 'quota');

            return response()->json(['error' => 'Monthly MCP allowance reached.'], 429);
        }
        $result = 'failed';
        try {
            $response = $next($request);
            $json = json_decode((string) $response->getContent(), true);
            if ($response->isSuccessful() && isset($json['result']) && empty($json['result']['isError'])) {
                $result = 'succeeded';
            }

            return $response;
        } finally {
            DB::table('pcp_mcp_events')->where('id', $event)->update(['result' => $result]);
        }
    }
}
