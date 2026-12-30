<?php

namespace App\Services;

use Illuminate\Support\Facades\Cache;

class HedwigDns
{
    public function check(bool $refresh = false, ?object $sender = null): array
    {
        $sender ??= app(HedwigDomains::class)->query()
            ->orderByRaw('d.domain = ? DESC', [config('hedwig.domain')])->orderBy('d.id')->firstOrFail();
        $key = 'hedwig.sender.'.hash('sha256', json_encode([$sender, config('hedwig')], JSON_THROW_ON_ERROR));
        if ($refresh) {
            Cache::forget($key);
        }

        return Cache::remember($key, 300, fn () => $this->inspect($sender));
    }

    protected function resolve(string $name, int $type): array|false
    {
        return @dns_get_record($name.'.', $type);
    }

    private function inspect(object $sender): array
    {
        $domain = $sender->domain;
        $identity = config('hedwig.identity');
        $address = config('hedwig.address');
        $pointer = implode('.', array_reverse(explode('.', $address))).'.in-addr.arpa';
        $zone = $this->zone($domain);
        $checks = [];
        foreach ([['A', $identity, DNS_A, 'ip', $address], ['PTR', $pointer, DNS_PTR, 'target', $identity]] as [$label, $name, $type, $field, $expected]) {
            $raw = $this->resolve($name, $type);
            $values = array_map(fn ($v) => strtolower(rtrim($v, '.')), array_column($raw ?: [], $field));
            $result = $raw === false ? 'Unknown' : (in_array($expected, $values, true) ? 'Matched' : ($values ? 'Mismatch' : 'Missing'));
            $checks[] = compact('label', 'name', 'result');
        }

        $dkim = $sender->selector.'._domainkey.'.$domain;
        foreach (['SPF' => $domain, 'DKIM' => $dkim, 'DMARC' => '_dmarc.'.$domain] as $label => $name) {
            $records = $this->resolve($name, DNS_TXT);
            $alias = $this->resolve($name, DNS_CNAME);
            $relative = $zone ? ($name === $zone ? '@' : substr($name, 0, -strlen($zone) - 1)) : $name;
            $record = compact('label', 'name', 'relative') + ['alias' => $alias[0]['target'] ?? null];
            if ($records === false || $alias === false) {
                $checks[] = $record + $this->plan('Unknown', null, 'The lookup failed. Recheck DNS before making changes.');
                continue;
            }
            // TXT lookups may follow an alias. Only use records at this exact owner.
            $values = [];
            foreach ($records as $row) {
                if (strtolower(rtrim($row['host'], '.')) === $name && isset($row['txt'])) {
                    $values[] = trim($row['txt']);
                }
            }
            $checks[] = $record + match ($label) {
                'SPF' => $this->spf($values, $address),
                'DKIM' => $this->dkim($values, $sender->public_key),
                'DMARC' => $this->dmarc($values, $domain, $zone),
            };
        }

        return ['time' => time(), 'domain' => $domain, 'id' => $sender->id, 'zone' => $zone, 'checks' => $checks];
    }

    private function zone(string $domain): ?string
    {
        // Prefer the delegated zone over assumptions about public suffixes.
        $name = $domain;
        for ($i = 0; $i < 8 && str_contains($name, '.'); $i++) {
            foreach ($this->resolve($name, DNS_SOA) ?: [] as $soa) {
                if (strtolower(rtrim($soa['host'], '.')) === $name) {
                    return $name;
                }
            }
            $name = explode('.', $name, 2)[1];
        }

        return null;
    }

    private function plan(string $result, ?string $value, string $instruction): array
    {
        return compact('result', 'value', 'instruction');
    }

    private function spf(array $values, string $ip): array
    {
        $existing = array_values(preg_grep('/^v=spf1(\s|$)/i', $values));
        $mechanism = 'ip4:'.$ip;
        if (count($existing) > 1) {
            return $this->plan('Multiple', null, "Consolidate the SPF policies into one record that includes $mechanism. Keep all authorized senders.");
        }
        if (!$existing) {
            return $this->plan('Missing', "v=spf1 $mechanism ~all", 'Add one TXT record. Keep all unrelated TXT records.');
        }
        $policy = $existing[0];
        $parts = preg_split('/\s+/', strtolower($policy));
        if (in_array($mechanism, $parts, true) || in_array('+'.$mechanism, $parts, true) || in_array($mechanism.'/32', $parts, true)) {
            return $this->plan('Published', $policy, 'The policy includes the HEDWIG IP. Keep this record.');
        }
        if (preg_match('/[[:cntrl:]]/', $policy) || preg_match('/\s[-~?]ip4:/i', $policy)) {
            return $this->plan('Review', null, "Review the existing SPF exclusions before authorizing $mechanism. Do not add a second SPF record.");
        }

        return $this->plan('Edit SPF', 'v=spf1 '.$mechanism.substr($policy, 6),
            'Edit the existing SPF record. This proposed value keeps its terms and explicitly authorizes the HEDWIG IP. Check whether an existing network or include already covers it.');
    }

    private function dkim(array $values, ?string $key): array
    {
        if (!$key) {
            return $this->plan('Preparing', null, 'Waiting for the public key from the mail host. Recheck in about two minutes.');
        }
        $value = 'v=DKIM1; k=rsa; p='.$key;
        if (!$values) {
            return $this->plan('Missing', $value, 'Add a single TXT record. Copy the entire public key, including the final characters.');
        }
        if (count($values) === 1 && preg_match('/(?:^|;)\s*p\s*=([^;]+)/i', $values[0], $match)
            && hash_equals($key, preg_replace('/\s+/', '', $match[1]))) {
            return $this->plan('Matched', $value, 'The published public key matches this domain’s HEDWIG key.');
        }

        return $this->plan('Conflict', null, 'This selector already has a different record. Choose another selector below to preserve the existing key.');
    }

    private function dmarc(array $values, string $domain, ?string $zone): array
    {
        $existing = array_values(preg_grep('/^v=DMARC1\b/i', $values));
        if (count($existing) === 1 && preg_match('/;\s*p\s*=\s*(none|quarantine|reject)\s*(;|$)/i', $existing[0])) {
            return $this->plan('Published', $existing[0], 'Keep your existing DMARC policy. No additional record is needed.');
        }
        if ($existing) {
            return $this->plan('Review', null, 'Review the existing DMARC policy. Publish one valid record and keep any stricter policy.');
        }
        if ($zone !== $domain || substr_count($domain, '.') > 1) {
            $parent = explode('.', $domain, 2)[1];
            while (str_contains($parent, '.')) {
                $policy = $this->resolve('_dmarc.'.$parent, DNS_TXT);
                if ($policy === false) {
                    return $this->plan('Unknown', null, 'Check the parent policy before adding a record.');
                }
                if (preg_grep('/^v=DMARC1\b/i', array_column($policy, 'txt'))) {
                    return $this->plan('Parent policy', null, "Review the policy at _dmarc.$parent before adding a subdomain override.");
                }
                $parent = explode('.', $parent, 2)[1];
            }
        }

        return $this->plan('Missing', 'v=DMARC1; p=none', 'Start with monitoring. Review alignment before switching to quarantine or reject.');
    }
}
