<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;
use SensitiveParameter;

class McpToken extends Model
{
    protected $table = 'pcp_mcp_tokens';

    protected $hidden = ['token_hash'];

    protected $casts = [
        'user_id' => 'integer', 'is_staff' => 'boolean', 'client_version' => 'integer',
        'expires_at' => 'datetime', 'last_used_at' => 'datetime',
    ];

    public function user(): BelongsTo
    {
        return $this->belongsTo(Operator::class, 'user_id');
    }

    public function validFor(Operator $user): bool
    {
        if ($this->user_id !== $user->id || ! $user->is_active || $this->is_staff !== $user->is_staff
            || ! $this->expires_at->isFuture()) {
            return false;
        }

        if ($user->is_staff) {
            return $this->client_version === null;
        }

        $client = $user->client;

        return $client && $client->temporary_until === null && $this->client_version === $client->session_version;
    }

    public static function authenticate(#[SensitiveParameter] string $plain): ?McpToken
    {
        if (! preg_match('/\Apcp_[0-9a-f]{64}\z/', $plain)) {
            return null;
        }

        // Load current permissions on every request. Only the role and client session version are pinned.
        $token = self::with('user.client')->where('token_hash', hash('sha256', $plain))->first();
        if (! $token?->user || ! $token->validFor($token->user)) {
            return null;
        }

        if (! $token->last_used_at || $token->last_used_at->lte(now()->subMinutes(5))) {
            $token->last_used_at = now();
            $token->save();
        }

        return $token;
    }
}
