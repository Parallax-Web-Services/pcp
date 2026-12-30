<?php

namespace App\Models;

use App\Services\McpActions;
use App\Services\McpAudit;
use App\Services\McpOAuth;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\ValidationException;
use SensitiveParameter;

class McpToken extends Model
{
    public const READ = [
        'pcp_list_sites' => 'Search sites', 'pcp_get_site' => 'Read site details',
        'pcp_check_destination' => 'Check DNS and HTTPS',
    ];
    public const GLOBAL = ['pcp_list_servers' => 'List servers', 'pcp_fleet_overview' => 'Inspect fleet inventory'];
    public const ACTIONS = [
        'pcp_request_deploy' => 'Deploy a staged bundle',
        'pcp_request_release' => 'Activate or roll back a release',
        'pcp_request_backup' => 'Create a backup', 'pcp_request_tls' => 'Renew a certificate',
        'pcp_request_service' => 'Reload a service', 'pcp_request_dns' => 'Change a DNS address',
        'pcp_request_disable_job' => 'Disable a scheduled job',
    ];

    protected $table = 'pcp_mcp_tokens';
    protected $hidden = ['token_hash'];
    protected $casts = [
        'user_id' => 'integer', 'is_staff' => 'boolean', 'client_version' => 'integer',
        'expires_at' => 'datetime', 'last_used_at' => 'datetime', 'tools' => 'array', 'sites' => 'array',
    ];

    public function user(): BelongsTo
    {
        return $this->belongsTo(Operator::class, 'user_id');
    }

    public static function readTools(Operator $user): array
    {
        return array_keys(self::READ + ($user->is_staff ? self::GLOBAL : []));
    }

    public static function issue(Operator $user, string $name, array $tools, ?array $sites, int $minutes): array
    {
        return DB::transaction(function () use ($user, $name, $tools, $sites, $minutes) {
            $allowed = self::readTools($user);
            if ($user->is_staff) {
                $allowed = [...$allowed, ...array_keys(McpActions::available())];
            }
            if (! $tools || array_diff($tools, $allowed) || $minutes < 1 || $minutes > 129600
                || ($sites !== null && (! $sites || array_intersect($tools, array_keys(self::GLOBAL))))) {
                throw ValidationException::withMessages(['tools' => 'Choose tools and sites within your permissions.']);
            }
            McpAudit::checkPlan($user->id, true);
            $plain = 'pcp_'.bin2hex(random_bytes(32));
            $token = new self;
            $token->user()->associate($user);
            $token->is_staff = $user->is_staff;
            $token->client_version = $user->is_staff ? null : $user->client->session_version;
            $token->name = $name;
            $token->tools = array_values(array_unique($tools));
            $token->sites = $sites === null ? null : array_values(array_unique($sites));
            $token->token_hash = hash('sha256', $plain);
            $token->expires_at = now()->addMinutes($minutes);
            if (! $token->validFor($user)) {
                throw ValidationException::withMessages(['name' => 'Sign in with an active account.']);
            }
            $token->save();
            McpAudit::record($user->id, $token->id, 'token.created', 'issued');

            return [$token, $plain];
        });
    }

    public function permissions(): array
    {
        // Unmodified v1 tokens never gain new tools when the server upgrades.
        $tools = $this->tools ?? [...array_keys(self::READ), 'pcp_list_servers'];
        $allowed = self::READ;
        if ($this->is_staff) {
            if ($this->sites === null) {
                $allowed += self::GLOBAL;
            }
            if (! $this->oauth_client_id) {
                $allowed += McpActions::available();
            }
        }

        return array_intersect_key($allowed, array_flip($tools));
    }

    public function validFor(Operator $user): bool
    {
        if ($this->user_id !== $user->id || ! $user->is_active || $this->is_staff !== $user->is_staff
            || ! $this->expires_at->isFuture()
            || ($this->oauth_resource !== null && $this->oauth_resource !== McpOAuth::resource())) {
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
        $token = self::with('user.client')->where('token_hash', hash('sha256', $plain))->first();
        if (! $token?->user || ! $token->validFor($token->user) || McpAudit::expired($token->user_id)) {
            return null;
        }

        if (! $token->last_used_at || $token->last_used_at->lte(now()->subMinutes(5))) {
            $token->last_used_at = now();
            $token->save();
        }

        return $token;
    }
}
