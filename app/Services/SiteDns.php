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
        $result = $this->lookup($domain, $refresh);
        if (isset($result['destination']['status'])) {
            // Classify cached and fresh answers before client responses lose the directory names.
            $result['destination']['displayStatus'] = self::displayStatus($result['destination'], $this->directory->local());
        }

        return $result;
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
        $key = 'pcp.destination.'.hash('sha256', $payload);
        if (! $refresh && ($result = Cache::get($key))) {
            return $result;
        }

        $process = new Process(['/usr/bin/python3', '-I', base_path('panel/dns_review.py'), '--web']);
        try {
            $process->setTimeout(12)->setInput($payload)->run();
        } catch (ProcessTimedOutException) {
            return ['state' => 'unknown'];
        }
        $result = $process->isSuccessful() ? json_decode($process->getOutput(), true) : null;
        if (! isset($result['destination']['status'])) {
            return ['state' => 'unknown'];
        }
        $healthy = in_array($result['destination']['status'], ['match', 'redirect', 'site_match', 'shared', 'redirect_seen'], true);
        Cache::put($key, $result, $healthy ? 300 : 30);

        return $result;
    }
}
