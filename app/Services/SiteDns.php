<?php

namespace App\Services;

use Illuminate\Support\Facades\Cache;
use Symfony\Component\Process\Exception\ProcessTimedOutException;
use Symfony\Component\Process\Process;

class SiteDns
{
    public static function publicName(string $domain): bool
    {
        return filter_var($domain, FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME)
            && preg_match('/\.[a-z][a-z0-9-]*$/iD', $domain)
            && ! preg_match('/\.(?:test|invalid|example|localhost|local|internal|onion|lan|home\.arpa)$/iD', $domain);
    }

    public function check(string $domain, bool $refresh): array
    {
        if (! self::publicName($domain)) {
            return ['state' => 'private'];
        }

        $key = 'pcp.web-dns.'.$domain;
        if (! $refresh && ($result = Cache::get($key))) {
            return $result;
        }

        $process = new Process(['/usr/bin/python3', '-I', base_path('panel/dns_review.py'), '--web']);
        try {
            $process->setTimeout(8)->setInput(json_encode($domain, JSON_THROW_ON_ERROR))->run();
        } catch (ProcessTimedOutException) {
            return ['state' => 'unknown'];
        }
        $result = $process->isSuccessful() ? json_decode($process->getOutput(), true) : null;
        if (! isset($result['state'])) {
            return ['state' => 'unknown'];
        }
        Cache::put($key, $result, $result['state'] === 'resolved' ? 300 : 30);

        return $result;
    }
}
