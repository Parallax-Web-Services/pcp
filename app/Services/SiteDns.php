<?php

namespace App\Services;

use Illuminate\Support\Facades\Cache;
use Symfony\Component\Process\Exception\ProcessTimedOutException;
use Symfony\Component\Process\Process;

class SiteDns
{
    public function __construct(private NodeDirectory $directory) {}

    public static function publicName(string $domain): bool
    {
        return filter_var($domain, FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME)
            && preg_match('/\.[a-z][a-z0-9-]*$/iD', $domain)
            && ! preg_match('/\.(?:test|invalid|example|localhost|local|internal|onion|lan|home\.arpa)$/iD', $domain);
    }

    public function check(string $domain, bool $refresh): array
    {
        return $this->describe($this->lookup($domain, $refresh));
    }

    /** Fleet reports reuse current checks without initiating probes or fetching the directory per hostname. */
    public function cached(string $domain, array $target, array $nodes): ?array
    {
        if (! self::publicName($domain)) {
            return null;
        }
        $payload = json_encode(['name' => $domain, 'target' => $target, 'nodes' => $nodes], JSON_THROW_ON_ERROR);
        $result = Cache::get($this->key($payload));

        return $result ? $this->describe($result + ['cached' => true]) : null;
    }

    private function key(string $payload): string
    {
        return 'pcp.destination.v2.'.hash('sha256', $payload);
    }

    private function describe(array $result): array
    {
        if (isset($result['destination']['status'])) {
            // Classify cached and fresh answers before client responses lose the directory names.
            $result['destination']['displayStatus'] = self::displayStatus($result['destination'], $this->directory->local());
        }
        $checked = strtotime($result['checkedAt'] ?? '') ?: null;
        $result['cached'] ??= false;
        $result['ageSeconds'] = $checked ? max(0, time() - $checked) : null;
        $result['freshnessSeconds'] = $checked ? $this->lifetime($result) : null;

        return $result;
    }

    private function lifetime(array $result): int
    {
        return in_array($result['destination']['status'] ?? null, ['match', 'redirect', 'site_match', 'shared', 'redirect_seen'], true)
            ? 300 : 30;
    }

    public static function displayStatus(array $destination, ?string $local): string
    {
        $status = $destination['status'];
        if (! in_array($status, ['match', 'site_match', 'redirect'], true)) {
            return $status;
        }

        $node = $destination['node'] ?? null;
        if (! $local || ! $node || empty($destination['matches'][$node])) {
            return 'unverified';
        }
        // A shared address alone cannot establish that a site moved to a peer.
        if (count($destination['matches']) > 1 && ($node !== $local || $status === 'match')) {
            return 'shared';
        }
        if ($node === $local) {
            return $status;
        }

        return $status === 'redirect' ? 'peer_redirect' : 'peer_match';
    }

    private function lookup(string $domain, bool $refresh): array
    {
        if (! self::publicName($domain)) {
            return ['state' => 'private'];
        }

        $payload = json_encode([
            'name' => $domain, 'target' => $this->directory->target($domain),
            'nodes' => $this->directory->nodes($refresh),
        ], JSON_THROW_ON_ERROR);
        $key = $this->key($payload);
        if (! $refresh && ($result = Cache::get($key))) {
            return $result + ['cached' => true];
        }

        $process = new Process(['/usr/bin/python3', '-I', base_path('panel/dns_review.py'), '--web']);
        try {
            $process->setTimeout(12)->setInput($payload)->run();
        } catch (ProcessTimedOutException) {
            Cache::forget($key);
            return ['state' => 'unknown'];
        }
        $result = $process->isSuccessful() ? json_decode($process->getOutput(), true) : null;
        if (! isset($result['destination']['status'], $result['checkedAt'])) {
            Cache::forget($key);
            return ['state' => 'unknown'];
        }
        $age = max(0, time() - strtotime($result['checkedAt']));
        Cache::put($key, $result, $this->lifetime($result) - $age);

        return $result;
    }
}
