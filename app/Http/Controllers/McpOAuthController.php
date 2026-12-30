<?php

namespace App\Http\Controllers;

use App\Models\McpToken;
use App\Services\McpInventory;
use App\Services\McpOAuth;
use DomainException;
use GuzzleHttp\Psr7\Query;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Validator;
use Illuminate\Validation\Rule;
use Illuminate\Validation\ValidationException;

class McpOAuthController
{
    public function resource()
    {
        return response()->json([
            'resource' => McpOAuth::resource(),
            'authorization_servers' => [McpOAuth::issuer()],
            'scopes_supported' => [McpOAuth::SCOPE],
            'bearer_methods_supported' => ['header'],
        ]);
    }

    public function metadata()
    {
        $issuer = McpOAuth::issuer();

        return response()->json([
            'issuer' => $issuer,
            'authorization_endpoint' => $issuer.'/oauth/authorize',
            'registration_endpoint' => $issuer.'/oauth/register',
            'token_endpoint' => $issuer.'/oauth/token',
            'revocation_endpoint' => $issuer.'/oauth/revoke',
            'response_types_supported' => ['code'],
            'response_modes_supported' => ['query'],
            'grant_types_supported' => ['authorization_code'],
            'code_challenge_methods_supported' => ['S256'],
            'scopes_supported' => [McpOAuth::SCOPE],
            'token_endpoint_auth_methods_supported' => ['none'],
            'revocation_endpoint_auth_methods_supported' => ['none'],
            'authorization_response_iss_parameter_supported' => true,
        ]);
    }

    private function error(string $error = 'invalid_request')
    {
        return response()->json(['error' => $error], 400);
    }

    public function register(Request $request)
    {
        if (! $request->isJson() || strlen($request->getContent()) > 16384) {
            return $this->error('invalid_client_metadata');
        }
        $data = json_decode($request->getContent(), true, 8);
        if (! is_array($data) || Validator::make($data, [
            'redirect_uris' => 'required|array|list|between:1,5',
            'redirect_uris.*' => 'required|string|distinct:strict',
        ])->fails()) {
            return $this->error('invalid_redirect_uri');
        }
        foreach ($data['redirect_uris'] as $uri) {
            if (! McpOAuth::redirectOrigin($uri)) {
                return $this->error('invalid_redirect_uri');
            }
        }
        if (Validator::make($data, [
            'client_name' => ['sometimes', 'required', 'string', 'max:64', 'not_regex:/[\p{Cc}\p{Cf}]/u'],
            'token_endpoint_auth_method' => 'sometimes|string|in:none',
            'response_types' => 'sometimes|array|list|size:1',
            'response_types.*' => 'required|string|in:code',
            'grant_types' => 'sometimes|array|list|contains:authorization_code',
            'grant_types.*' => 'required|string|distinct:strict|in:authorization_code,refresh_token',
            'scope' => ['sometimes', 'string', Rule::in([McpOAuth::SCOPE])],
        ])->fails()) {
            return $this->error('invalid_client_metadata');
        }

        $name = trim($data['client_name'] ?? 'MCP client');
        $id = bin2hex(random_bytes(24));
        $clients = DB::table('pcp_mcp_oauth_clients');
        // Unapproved public registrations expire quickly. Consent renews an active registration.
        (clone $clients)->where('expires_at', '<=', now())->delete();
        $clients->insert([
            'id' => $id, 'name' => $name, 'resource' => McpOAuth::resource(),
            'redirect_uris' => json_encode($data['redirect_uris']), 'expires_at' => now()->addDay(),
        ]);

        return response()->json([
            'client_id' => $id, 'client_id_issued_at' => time(), 'client_name' => $name,
            'redirect_uris' => $data['redirect_uris'], 'grant_types' => ['authorization_code'],
            'response_types' => ['code'], 'token_endpoint_auth_method' => 'none', 'scope' => McpOAuth::SCOPE,
        ], 201);
    }

    /** Preserve exact protocol values and reject duplicate parameters before PHP can collapse them. */
    private function parameters(Request $request): ?array
    {
        if ($request->isMethod('GET')) {
            $raw = $request->server('QUERY_STRING', '');
        } elseif ($request->getContentTypeFormat() === 'form' && ! $request->getQueryString()
            && ! $request->headers->has('Authorization')) {
            $raw = $request->getContent();
        } else {
            return null;
        }
        if (strlen($raw) > 16384) {
            return null;
        }
        $fields = Query::parse($raw);
        foreach ($fields as $value) {
            if (! is_string($value)) {
                return null;
            }
        }

        return $fields;
    }

    public function authorize(Request $request, McpInventory $inventory)
    {
        $data = $this->parameters($request);
        if (! $data || ($data['response_type'] ?? '') !== 'code' || ($data['response_mode'] ?? 'query') !== 'query'
            || ($data['code_challenge_method'] ?? '') !== 'S256'
            || ! preg_match('/\A[A-Za-z0-9_-]{43}\z/', $data['code_challenge'] ?? '')
            || ! preg_match('/\A[\x20-\x7e]{0,1024}\z/', $data['state'] ?? '')) {
            return $this->error();
        }
        $client = McpOAuth::client($data['client_id'] ?? '', $data['redirect_uri'] ?? '');
        if (! $client) {
            return $this->error();
        }
        if (($data['resource'] ?? '') !== McpOAuth::resource()) {
            return $this->error('invalid_target');
        }
        if (($data['scope'] ?? McpOAuth::SCOPE) !== McpOAuth::SCOPE) {
            return $this->error('invalid_scope');
        }

        $pending = [
            'id' => bin2hex(random_bytes(24)), 'user_id' => $request->user()->id, 'until' => time() + 600,
            'client_id' => $client->id, 'redirect_uri' => $data['redirect_uri'], 'resource' => $data['resource'],
            'code_challenge' => $data['code_challenge'], 'state' => $data['state'] ?? null,
        ];
        $request->session()->put('mcp_consent', $pending);

        return $this->choices($request, $inventory, $client, $pending);
    }

    public function consent(Request $request, McpInventory $inventory)
    {
        $pending = $request->session()->get('mcp_consent');
        if (! $pending || $pending['until'] < time() || $pending['user_id'] !== $request->user()->id
            || $pending['id'] !== $request->post('request_id') || $pending['resource'] !== McpOAuth::resource()
            || ! ($client = McpOAuth::client($pending['client_id'], $pending['redirect_uri']))) {
            return $this->error();
        }

        if ($request->post('decision') === 'allow') {
            return $this->choices($request, $inventory, $client, $pending);
        }
        if ($request->post('decision') !== 'deny') {
            return $this->error();
        }

        return $this->callback($request, $pending, ['error' => 'access_denied']);
    }

    private function choices(Request $request, McpInventory $inventory, object $client, array $pending)
    {
        $user = $request->user();
        $tools = McpToken::READ + ($user->is_staff ? McpToken::GLOBAL : []);
        try {
            $sites = $inventory->visibleSites($user);
        } catch (DomainException) {
            abort(503, 'The hosting inventory is unavailable. Try reconnecting later.');
        }
        $error = null;
        if ($request->isMethod('POST')) {
            $selected = $request->post();
            $all = ($selected['all_sites'] ?? '') === '1';
            $validator = Validator::make($selected, [
                'tools' => 'required|array|list', 'tools.*' => ['string', 'distinct:strict', Rule::in(array_keys($tools))],
                'sites' => [$all ? 'prohibited' : 'required', 'array', 'list'],
                'sites.*' => ['string', 'distinct:strict', Rule::in(array_keys($sites))],
            ]);
            if ($validator->fails()) {
                $error = 'Choose at least one tool. Select specific sites or allow all sites.';
            } elseif (! $all && array_intersect($selected['tools'], array_keys(McpToken::GLOBAL))) {
                $error = 'Server and fleet tools require access to all sites. Clear these tools to share selected sites.';
            } else {
                $code = McpOAuth::approve($user, $pending, $selected['tools'], $all ? null : $selected['sites']);

                return $this->callback($request, $pending, ['code' => $code]);
            }
        }
        $origin = McpOAuth::redirectOrigin($pending['redirect_uri']);
        $request->attributes->set('mcp_oauth_origin', $origin);

        return response()->view('mcp-oauth', compact('client', 'user', 'pending', 'origin', 'tools', 'sites', 'error'),
            $error ? 422 : 200);
    }

    private function callback(Request $request, array $pending, array $result)
    {
        $request->session()->forget('mcp_consent');
        $result['iss'] = McpOAuth::issuer();
        if ($pending['state'] !== null) {
            $result['state'] = $pending['state'];
        }

        return redirect()->away($pending['redirect_uri'].'?'.Query::build($result), 303);
    }

    public function token(Request $request)
    {
        $data = $this->parameters($request);
        if (! $data || isset($data['client_secret']) || ! isset($data['grant_type'])) {
            return $this->error();
        }
        if ($data['grant_type'] !== 'authorization_code') {
            return $this->error('unsupported_grant_type');
        }
        if (($data['scope'] ?? McpOAuth::SCOPE) !== McpOAuth::SCOPE) {
            return $this->error('invalid_scope');
        }
        if (($data['resource'] ?? '') !== McpOAuth::resource()) {
            return $this->error('invalid_target');
        }
        $client = McpOAuth::client($data['client_id'] ?? '', $data['redirect_uri'] ?? '');
        if (! $client || ! preg_match('/\A[0-9a-f]{64}\z/', $data['code'] ?? '')
            || ! preg_match('/\A[A-Za-z0-9._~-]{43,128}\z/', $data['code_verifier'] ?? '')) {
            return $this->error('invalid_grant');
        }
        try {
            $token = McpOAuth::exchange($data, $client);
        } catch (ValidationException) {
            return $this->error('invalid_grant');
        }
        if (! $token) {
            return $this->error('invalid_grant');
        }

        return response()->json([
            'access_token' => $token, 'token_type' => 'Bearer', 'expires_in' => McpOAuth::MINUTES * 60,
            'scope' => McpOAuth::SCOPE,
        ]);
    }

    public function revoke(Request $request)
    {
        $data = $this->parameters($request);
        if (! $data || isset($data['client_secret']) || empty($data['token']) || empty($data['client_id'])) {
            return $this->error();
        }
        DB::transaction(function () use ($data) {
            $token = McpToken::where('token_hash', hash('sha256', $data['token']))
                ->where('oauth_client_id', $data['client_id'])->where('oauth_resource', McpOAuth::resource())
                ->lockForUpdate()->first();
            McpOAuth::revoke($token);
        });

        return response('');
    }
}
