<?php

namespace App\Services;

use App\Models\McpToken;
use App\Models\Operator;
use Illuminate\Support\Facades\DB;
use SensitiveParameter;

final class McpOAuth
{
    public const SCOPE = 'mcp:read';
    public const MINUTES = 60;

    public static function issuer(): string
    {
        return config('pcp.hostname') ? 'https://'.config('pcp.hostname') : url('');
    }

    public static function resource(): string
    {
        return self::issuer().'/mcp';
    }

    /** Only explicit HTTPS callbacks and desktop loopback listeners can be registered. */
    public static function redirectOrigin(string $uri): ?string
    {
        if (strlen($uri) > 1024 || ! preg_match('~\A(https?://([a-zA-Z0-9.-]+|\[::1\])(?::([1-9][0-9]{0,4}))?)(?:/[-a-zA-Z0-9_./]*)?\z~', $uri, $parts)
            || (int) ($parts[3] ?? 0) > 65535 || preg_match('~/\.{1,2}(/|$)~', $uri)) {
            return null;
        }
        if (str_starts_with($uri, 'http://')) {
            return isset($parts[3]) && in_array($parts[2], ['localhost', '127.0.0.1', '[::1]'], true)
                ? $parts[1] : null;
        }
        $allowed = array_map('trim', explode(',', (string) config('pcp.oauth_redirect_uris')));

        return in_array($uri, $allowed, true) ? $parts[1] : null;
    }

    public static function client(string $id, string $redirect): ?object
    {
        if (! preg_match('/\A[0-9a-f]{48}\z/', $id) || ! self::redirectOrigin($redirect)) {
            return null;
        }
        $client = DB::table('pcp_mcp_oauth_clients')->where('id', $id)->where('resource', self::resource())
            ->where('expires_at', '>', now())->first();

        return $client && in_array($redirect, json_decode($client->redirect_uris), true) ? $client : null;
    }

    public static function approve(Operator $user, array $pending, array $tools, ?array $sites): string
    {
        $code = bin2hex(random_bytes(32));
        $codes = DB::table('pcp_mcp_oauth_codes');
        // Keep used codes through the access token lifetime to detect a replay.
        (clone $codes)->where('expires_at', '<', now()->subMinutes(self::MINUTES))->delete();
        DB::table('pcp_mcp_oauth_clients')->where('id', $pending['client_id'])->update(['expires_at' => now()->addDays(90)]);
        $codes->insert([
            'code_hash' => hash('sha256', $code), 'client_id' => $pending['client_id'],
            'user_id' => $user->id, 'is_staff' => $user->is_staff,
            'client_version' => $user->is_staff ? null : $user->client->session_version,
            'resource' => self::resource(), 'redirect_uri' => $pending['redirect_uri'],
            'challenge' => $pending['code_challenge'], 'expires_at' => now()->addMinutes(2),
            'tools' => json_encode($tools), 'sites' => $sites === null ? null : json_encode($sites),
        ]);

        return $code;
    }

    public static function exchange(#[SensitiveParameter] array $data, object $client): ?string
    {
        $challenge = rtrim(strtr(base64_encode(hash('sha256', $data['code_verifier'], true)), '+/', '-_'), '=');
        $digest = hash('sha256', $data['code']);

        return DB::transaction(function () use ($data, $client, $digest, $challenge) {
            $query = DB::table('pcp_mcp_oauth_codes')->where('code_hash', $digest);
            $grant = $query->lockForUpdate()->first();
            if (! $grant || $grant->client_id !== $client->id || $grant->redirect_uri !== $data['redirect_uri']
                || $grant->resource !== $data['resource'] || ! hash_equals($grant->challenge, $challenge)) {
                return null;
            }
            if ($grant->redeemed_at !== null) {
                self::revoke(McpToken::whereKey($grant->token_id)->where('oauth_client_id', $client->id)->first());

                return null;
            }
            $user = Operator::with('client')->find($grant->user_id);
            if ($grant->expires_at <= now()->toDateTimeString() || ! $user?->is_active
                || $user->is_staff !== (bool) $grant->is_staff
                || (! $user->is_staff && (! $user->client || $user->client->temporary_until !== null
                    || $user->client->session_version !== $grant->client_version))) {
                return null;
            }
            [$token, $plain] = McpToken::issue($user, 'OAuth · '.$client->name, json_decode($grant->tools),
                $grant->sites === null ? null : json_decode($grant->sites), self::MINUTES);
            $token->oauth_resource = $grant->resource;
            $token->oauth_client_id = $client->id;
            $token->save();
            $query->update(['redeemed_at' => now(), 'token_id' => $token->id]);

            return $plain;
        });
    }

    public static function revoke(?McpToken $token): void
    {
        if ($token) {
            McpAudit::record($token->user_id, $token->id, 'token.revoked', 'revoked');
            $token->delete();
        }
    }
}
