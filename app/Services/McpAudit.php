<?php

namespace App\Services;

use App\Models\McpToken;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\ValidationException;

final class McpAudit
{
    public static function record(int $user, ?int $token, string $event, string $result, ?string $target = null, ?string $request = null): int
    {
        return DB::table('pcp_mcp_events')->insertGetId([
            'user_id' => $user, 'token_id' => $token, 'event' => $event, 'result' => $result,
            'target' => $target, 'request_id' => $request, 'created_at' => now(),
        ]);
    }

    public static function expired(int $user): bool
    {
        return DB::table('pcp_mcp_plans')->where('user_id', $user)->where('expires_at', '<=', now())->exists();
    }

    public static function usage(int $user)
    {
        return DB::table('pcp_mcp_events')->where('user_id', $user)
            ->where('created_at', '>=', now('UTC')->startOfMonth())
            ->whereIn('event', array_keys(McpToken::READ + McpToken::GLOBAL + McpToken::ACTIONS))
            ->whereNotIn('result', ['denied', 'quota']);
    }

    // SQLite uses IMMEDIATE transactions so competing requests cannot reserve the same last unit.
    public static function checkPlan(int $user, bool $issuing): void
    {
        $plan = DB::table('pcp_mcp_plans')->where('user_id', $user)->first();
        if (! $plan) {
            return;
        }
        if (self::expired($user)) {
            throw ValidationException::withMessages(['plan' => 'MCP access has expired. Contact the operator.']);
        }
        if ($issuing && $plan->max_tokens !== null
            && McpToken::where('user_id', $user)->where('expires_at', '>', now())->count() >= $plan->max_tokens) {
            throw ValidationException::withMessages(['plan' => 'Token limit reached. Revoke an unused token first.']);
        }
        if (! $issuing && $plan->monthly_calls !== null && self::usage($user)->count() >= $plan->monthly_calls) {
            throw ValidationException::withMessages(['plan' => 'Monthly MCP allowance reached.']);
        }
    }

    public static function begin(McpToken $token, string $name, ?string $target): int
    {
        return DB::transaction(function () use ($token, $name, $target) {
            self::checkPlan($token->user_id, false);

            return self::record($token->user_id, $token->id, $name, 'started', $target);
        });
    }
}
