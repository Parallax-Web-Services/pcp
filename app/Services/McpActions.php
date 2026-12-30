<?php

namespace App\Services;

use App\Models\McpToken;
use App\Models\Operator;
use App\Models\SiteArchive;
use DomainException;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Str;
use Symfony\Component\HttpFoundation\IpUtils;
use Throwable;

final class McpActions
{
    private const ADAPTER = [
        'pcp_request_deploy' => 'deploy',
        'pcp_request_backup' => 'backup', 'pcp_request_tls' => 'renew-tls',
        'pcp_request_service' => 'reload-service', 'pcp_request_dns' => 'dns-address',
    ];

    public function __construct(private McpInventory $inventory, private Hosting $host) {}

    public static function available(): array
    {
        if (config('pcp.native_socket')) {
            return [];
        }

        return config('pcp.action_socket') ? McpToken::ACTIONS : array_diff_key(McpToken::ACTIONS, self::ADAPTER);
    }

    private function plan(McpToken $token, string $tool, array $args): array
    {
        if (! $token->user?->is_staff || ! $token->validFor($token->user) || McpAudit::expired($token->user_id)
            || ! isset($token->permissions()[$tool], self::available()[$tool])) {
            throw new DomainException('This action is unavailable.');
        }
        $name = $args['domain'] ?? null;
        if (! is_string($name) || strlen($name) > 253 || ! filter_var($name, FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME)) {
            throw new DomainException('Enter a site hostname.');
        }
        $name = strtolower($name);
        $site = null;
        foreach ($this->inventory->visibleSites($token->user, $token->sites) as $key => $group) {
            if (in_array($name, $group['domains'], true)) {
                if ($site !== null) {
                    throw new DomainException('Resolve the ambiguous hosting record first.');
                }
                $site = $key;
                $primary = $group['primary'];
            }
        }
        if (! $site || ! ($state = $this->host->receipt($site))) {
            throw new DomainException('A configured site within this connection is required.');
        }
        $active = $state['active'] ?? null;
        $extra = [];
        $socket = config('pcp.action_socket');
        $operation = self::ADAPTER[$tool] ?? null;
        $params = [];
        if ($tool === 'pcp_request_deploy') {
            $release = $args['release'] ?? null;
            if (! is_string($release) || ! preg_match('/\A(?:[0-9a-f]{40}|[0-9a-f]{64})\z/', $release) || $release === $active) {
                throw new DomainException('Specify the full hash of a staged release.');
            }
            $params = ['release' => $release];
        } elseif ($tool === 'pcp_request_release') {
            $release = $args['release'] ?? null;
            if (! is_string($release) || ! preg_match('/\A(?:[0-9a-f]{40}|[0-9a-f]{64})\z/', $release)
                || $release === $active || ! in_array($release, array_column($state['releases'] ?? [], 'sha'), true)) {
                throw new DomainException('Select a different installed release by its full hash.');
            }
            $operation = 'activate';
            $socket = config('pcp.socket');
            $params = ['release' => $release];
        } elseif ($tool === 'pcp_request_disable_job') {
            $job = $args['job'] ?? null;
            if (! is_string($job) || ! preg_match('/\A[a-zA-Z0-9_-]{1,32}\z/', $job)
                || ! ($extra = collect($state['schedules'] ?? [])->firstWhere('name', '===', $job))) {
                throw new DomainException('Select an existing scheduled job.');
            }
            $operation = 'disable-job';
            $socket = config('pcp.socket');
            $params = ['name' => $job];
        } elseif ($tool === 'pcp_request_dns') {
            if (! is_string($args['address'] ?? null) || ! filter_var($args['address'], FILTER_VALIDATE_IP, FILTER_FLAG_GLOBAL_RANGE)
                || IpUtils::checkIp($args['address'], ['224.0.0.0/4', 'ff00::/8'])) {
                throw new DomainException('Enter a public IPv4 or IPv6 address.');
            }
            $params = ['hostname' => $name, 'address' => $args['address']];
        } elseif ($tool === 'pcp_request_tls') {
            $params = ['hostname' => $name];
        }
        $expected = match ($tool) {
            'pcp_request_release', 'pcp_request_deploy' => 'release', 'pcp_request_disable_job' => 'job', 'pcp_request_dns' => 'address', default => null,
        };
        if (array_diff(array_keys($args), array_filter(['domain', $expected]))) {
            throw new DomainException('Unexpected action arguments.');
        }
        $snapshot = hash('sha256', json_encode([$site, $name, $primary, $active, $extra, $operation, $socket, $params], JSON_THROW_ON_ERROR));

        return compact('site', 'primary', 'active', 'name', 'snapshot', 'socket', 'operation', 'params');
    }

    public function submit(McpToken $token, string $tool, array $args): array
    {
        $plan = $this->plan($token, $tool, $args);
        return DB::transaction(function () use ($token, $tool, $args, $plan) {
            if (SiteArchive::withTrashed()->where('domain', $plan['site'])->exists()) {
                throw new DomainException('This site is unavailable.');
            }
            $existing = DB::table('pcp_mcp_requests')->where('token_id', $token->id)
                ->where('snapshot', $plan['snapshot'])->where('state', 'pending')->where('expires_at', '>', now())->first();
            if ($existing) {
                return ['requestId' => $existing->id, 'state' => 'pending', 'expiresAt' => $existing->expires_at];
            }
            $id = (string) Str::uuid();
            $expires = now()->addMinutes(15)->toDateTimeString();
            DB::table('pcp_mcp_requests')->insert([
                'id' => $id, 'user_id' => $token->user_id, 'token_id' => $token->id,
                'site' => $plan['site'], 'domain' => $plan['name'], 'tool' => $tool,
                'arguments' => json_encode(['inputs' => $args, 'primary' => $plan['primary'], 'active' => $plan['active']], JSON_THROW_ON_ERROR),
                'snapshot' => $plan['snapshot'], 'state' => 'pending', 'expires_at' => $expires,
                'created_at' => now(), 'updated_at' => now(),
            ]);
            McpAudit::record($token->user_id, $token->id, 'action.requested', 'pending', $plan['name'], $id);

            return ['requestId' => $id, 'state' => 'pending', 'expiresAt' => $expires];
        });
    }

    public function review(Operator $reviewer, string $id, bool $approve, string $confirmation): string
    {
        abort_unless($reviewer->is_active && $reviewer->is_staff, 403);
        // Claim once before contacting a host. A timeout or worker crash must never trigger an automatic retry.
        [$row, $plan, $status] = DB::transaction(function () use ($reviewer, $id, $approve, $confirmation) {
            $row = DB::table('pcp_mcp_requests')->where('id', $id)->first();
            abort_unless($row, 404);
            abort_unless($row->state === 'pending', 409);
            $plan = null;
            $status = 'rejected';
            if ($approve) {
                if ($confirmation !== $row->domain) {
                    throw new DomainException('Type the exact requested hostname to approve.');
                }
                $token = McpToken::with('user.client')->find($row->token_id);
                $status = 'expired';
                if ($token && $row->expires_at > now()->toDateTimeString()) {
                    try {
                        $plan = $this->plan($token, $row->tool, json_decode($row->arguments, true, flags: JSON_THROW_ON_ERROR)['inputs']);
                        $status = hash_equals($row->snapshot, $plan['snapshot']) && $row->site === $plan['site'] ? 'running' : 'stale';
                    } catch (DomainException) {
                        $status = 'stale';
                    }
                }
            }
            $claimed = DB::table('pcp_mcp_requests')->where('id', $id)->where('state', 'pending')->update([
                'state' => $status, 'reviewer' => $reviewer->id, 'updated_at' => now(),
            ]);
            abort_unless($claimed, 409);
            McpAudit::record($reviewer->id, $row->token_id, 'action.reviewed', $status, $row->domain, $id);

            return [$row, $plan, $status];
        });
        if ($status !== 'running') {
            return $status;
        }
        try {
            $this->host->send($plan['socket'], $plan['operation'], $plan['site'], $plan['params']);
            $status = 'confirmed';
        } catch (Throwable) {
            $status = 'unconfirmed';
        }
        DB::transaction(function () use ($status, $row, $reviewer, $id) {
            DB::table('pcp_mcp_requests')->where('id', $id)->update(['state' => $status, 'updated_at' => now()]);
            McpAudit::record($reviewer->id, $row->token_id, 'action.executed', $status, $row->domain, $id);
        });

        return $status;
    }
}
