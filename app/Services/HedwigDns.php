<?php

namespace App\Services;

use Illuminate\Support\Facades\Cache;

class HedwigDns
{
    public function check(bool $refresh = false): array
    {
        $key = 'hedwig.dns.'.hash('sha256', json_encode(config('hedwig'), JSON_THROW_ON_ERROR));
        if ($refresh) {
            Cache::forget($key);
        }

        return Cache::remember($key, 300, function () {
            $identity = config('hedwig.identity');
            $address = config('hedwig.address');
            $domain = config('hedwig.domain');
            $pointer = implode('.', array_reverse(explode('.', $address))).'.in-addr.arpa';
            $dkim = config('hedwig.selector').'._domainkey.'.$domain;
            return ['time' => time(), 'checks' => [
                $this->record('A', $identity, DNS_A, 'ip', $address),
                $this->record('PTR', $pointer, DNS_PTR, 'target', $identity),
                $this->record('SPF', $domain, DNS_TXT, 'txt', '/^v=spf1(\s|$)/i'),
                $this->record('DKIM', $dkim, DNS_TXT, 'txt', '/(?:^|;)\s*p\s*=\s*[a-z0-9+\/]/i'),
                $this->record('DMARC', '_dmarc.'.$domain, DNS_TXT, 'txt', '/^v=DMARC1\s*;/i'),
            ]];
        });
    }

    protected function resolve(string $name, int $type): array|false
    {
        return @dns_get_record($name.'.', $type);
    }

    private function record(string $label, string $name, int $type, string $field, string $expected): array
    {
        $records = $this->resolve($name, $type);
        $values = array_column($records ?: [], $field);
        $matches = array_filter($values, fn ($value) => $type === DNS_TXT
            ? preg_match($expected, trim($value)) : strtolower(rtrim($value, '.')) === strtolower($expected));
        $result = match (true) {
            $records === false => 'Unknown',
            count($matches) > 1 => 'Multiple',
            count($matches) === 1 => $type === DNS_TXT ? 'Published' : 'Matched',
            $type !== DNS_TXT && $values => 'Mismatch',
            default => 'Missing',
        };

        return compact('label', 'name', 'result');
    }
}
