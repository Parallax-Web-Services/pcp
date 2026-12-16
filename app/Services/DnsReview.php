<?php

namespace App\Services;

class DnsReview
{
    public const LABELS = [
        'source' => 'Points to source', 'other' => 'Other public IPs', 'mixed' => 'Mixed routing',
        'missing' => 'No web address', 'unknown' => 'Needs DNS review', 'unchecked' => 'Unchecked',
    ];

    public static function present(array $row): array
    {
        $names = $row['dns']['names'] ?? [];
        $primary = $names[$row['domain']] ?? [];
        $state = $primary['status'] ?? 'unchecked';
        $label = self::LABELS[$state];
        $summary = null;
        $codes = [];
        foreach ($primary['responses'] ?? [] as $records) {
            foreach (['A', 'AAAA'] as $type) {
                $codes[] = $records[$type]['code'] ?? null;
            }
        }
        if (count($codes) === 4 && count(array_unique($codes)) === 1) {
            if ($codes[0] === 'NXDOMAIN') {
                $label = 'Hostname not found';
            } elseif ($codes[0] === 'UNAVAILABLE') {
                $summary = 'Neither public resolver returned a response.';
            } elseif ($codes[0] && $codes[0] !== 'NOERROR') {
                $label = 'Web address unresolved';
                $summary = 'Google and Cloudflare returned '.$codes[0].' for A and AAAA.';
            }
        }
        if ($summary === null && $state === 'other') {
            $summary = 'A proxy can hide the origin.';
        }

        $zones = $details = $aliases = [];
        foreach ($names as $name => $dns) {
            if (str_starts_with($name, '*.')) {
                $details['wildcard']['names'][] = $name;
                $details['wildcard']['providers'] = [];
                continue;
            }
            if ($dns['status'] !== $state) {
                $aliases[$name] = self::LABELS[$dns['status']];
            }
            $providers = [];
            foreach ($dns['responses'] as $resolver => $records) {
                $rows = [];
                foreach ($records as $type => $record) {
                    $values = $record['nameservers'] ?? $record['addresses'] ?? [];
                    sort($values, SORT_STRING);
                    $line = ['code' => $record['code'], 'chain' => $record['cnames'] ?? [],
                        'values' => $values, 'ttl' => $record['ttl'] ?? null];
                    $key = json_encode($line, JSON_THROW_ON_ERROR);
                    $rows[$key] ??= $line + ['types' => []];
                    $rows[$key]['types'][] = $type;
                    if ($type === 'NS' && $values && $record['code'] === 'NOERROR') {
                        $zoneKey = json_encode([$name, $values], JSON_THROW_ON_ERROR);
                        $zones[$zoneKey] ??= ['zone' => $name, 'servers' => $values, 'parent' => null, 'resolvers' => []];
                        $zones[$zoneKey]['resolvers'][$resolver] = $resolver;
                    }
                }
                $lines = array_values($rows);
                $key = json_encode($lines, JSON_THROW_ON_ERROR);
                $providers[$key] ??= ['names' => [], 'rows' => $lines];
                $providers[$key]['names'][] = $resolver;
            }
            if (isset($dns['delegation'])) {
                $ref = $dns['delegation'];
                $servers = $ref['nameservers'];
                sort($servers, SORT_STRING);
                $key = json_encode([$ref['zone'], $servers], JSON_THROW_ON_ERROR);
                $zones[$key] ??= ['zone' => $ref['zone'], 'servers' => $servers, 'resolvers' => []];
                $zones[$key]['parent'] = $ref['parent'];
            }
            $providers = array_values($providers);
            $key = json_encode($providers, JSON_THROW_ON_ERROR);
            $details[$key] ??= ['names' => [], 'providers' => $providers];
            $details[$key]['names'][] = $name;
        }
        return compact('state', 'label', 'summary', 'zones', 'details', 'aliases') + ['addresses' => $primary['addresses'] ?? []];
    }
}
