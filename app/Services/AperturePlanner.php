<?php

declare(strict_types=1);

namespace App\Services;

use InvalidArgumentException;
use RuntimeException;

final class AperturePlanner
{
    public function catalog(): array
    {
        $json = file_get_contents(__DIR__.'/../../config/hosting-profiles.json');
        if ($json === false) {
            throw new RuntimeException('Unable to read the hosting profile catalog.');
        }

        return json_decode($json, true, flags: JSON_THROW_ON_ERROR);
    }

    public function plan(string $profileId, string $site, string $hostname, string $origin): array
    {
        $profile = $this->catalog()['profiles'][$profileId] ?? null;
        if ($profile === null) {
            throw new InvalidArgumentException('Unknown hosting profile.');
        }
        if (! preg_match('/^[a-z][a-z0-9-]{0,47}$/D', $site)) {
            throw new InvalidArgumentException('Use a site ID of up to 48 lowercase ASCII letters, digits or hyphens, starting with a letter.');
        }

        $hostname = strtolower($hostname);
        if (str_ends_with($hostname, '.')) {
            $hostname = substr($hostname, 0, -1);
        }
        if (strlen($hostname) > 253 || ! str_contains($hostname, '.') || str_ends_with($hostname, '.')
            || ! filter_var($hostname, FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME)
            || preg_match('/\.(?:[0-9]+|0x[0-9a-f]*)$/D', $hostname)) {
            throw new InvalidArgumentException('Use an exact DNS hostname. Wildcard and IP registrations are unavailable.');
        }

        $plan = [
            'status' => 'blocked',
            'profile' => $profileId,
            'brand' => $profile['brand'],
            'site' => $site,
            'hostname' => $hostname,
        ];
        if ($profile['state'] !== 'integration') {
            return $plan + ['requirements' => $profile['requirements']];
        }

        $backend = ['name' => $site.'-1', 'site' => $site, 'health_path' => $profile['healthPath']];
        if ($profile['origin'] === 'php-fpm') {
            if (strlen($origin) > 107 || ! preg_match('~^/(?:[A-Za-z0-9_-][A-Za-z0-9_.-]*/)*[A-Za-z0-9_-][A-Za-z0-9_.-]*[.]sock$~D', $origin)) {
                throw new InvalidArgumentException('Use an absolute private PHP-FPM .sock path of at most 107 bytes.');
            }
            $backend['php_fpm_socket'] = $origin;
        } else {
            if (! preg_match('/^127[.]0[.]0[.]1:([1-9][0-9]{0,4})$/D', $origin, $port) || (int) $port[1] > 65535) {
                throw new InvalidArgumentException('Use an IPv4 loopback HTTP origin with a valid port.');
            }
            $backend['address'] = $origin;
            $backend['application_host'] = $hostname;
        }

        $plan['status'] = 'plan-only';

        return $plan + [
            'backend_fragment' => $backend,
            'park_argv' => ['aperture', 'vhost:add', $hostname],
            'bind_argv' => ['aperture', 'vhost:bind', $hostname, '--site', $site],
            'requirements' => $profile['requirements'],
            'operator_preconditions' => [
                'Prepare an isolated worker and verify its readiness.',
                'Merge the fragment into an operator-owned pool and validate the complete configuration.',
                'Use the registry, pool and loopback administration listener of the running gateway.',
                'Bind only after readiness. Manage DNS and public TLS separately.',
            ],
        ];
    }
}
