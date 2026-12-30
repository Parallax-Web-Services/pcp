<?php

namespace App\Services;

use DomainException;
use Illuminate\Support\Facades\DB;
use JsonException;

final class FleetSnapshot
{
    public const MAX_BYTES = 262144;

    private const COUNTS = ['releaseCount', 'backupCount', 'scheduleCount', 'importedScheduleCount'];

    private const TIMES = ['receiptUpdatedAt', 'activeInstalledAt', 'previewCertificateExpiresAt'];

    public function __construct(private NodeDirectory $directory) {}

    public function export(array $sites): string
    {
        $hostname = $this->directory->local();
        if (! $hostname) {
            throw new DomainException('Configure a public node hostname first.');
        }
        $json = json_encode(['hostname' => $hostname, 'observedAt' => time(), 'sites' => $sites], JSON_THROW_ON_ERROR);
        $this->validate($json, $hostname);

        return $json;
    }

    /** A separate revocable credential can only replace its own peer's latest report. */
    public function accept(#[\SensitiveParameter] string $token, #[\SensitiveParameter] string $json): void
    {
        $hash = hash('sha256', $token);
        $peer = DB::table('fleet_snapshots')->where('token_hash', $hash);
        $hostname = (clone $peer)->value('hostname');
        abort_unless($hostname && $hostname !== $this->directory->local() && ! $this->directory->follower(), 404);
        $report = $this->validate($json, $hostname);
        $changed = $peer->where('hostname', $hostname)->where(function ($query) use ($report) {
            $query->whereNull('observed_at')->orWhere('observed_at', '<', $report['observedAt']);
        })->update([
            'observed_at' => $report['observedAt'],
            'sites' => json_encode($report['sites'], JSON_THROW_ON_ERROR),
        ]);
        abort_unless($changed, 409);
    }

    /** Reject extra fields so a peer cannot accidentally publish a raw receipt or user data. */
    private function validate(string $json, string $hostname): array
    {
        if (strlen($json) > self::MAX_BYTES) {
            throw new DomainException('Snapshot too large.');
        }
        try {
            $data = json_decode($json, true, 8, JSON_THROW_ON_ERROR);
        } catch (JsonException) {
            throw new DomainException('Invalid snapshot.');
        }
        if (! is_array($data) || count($data) !== 3 || ($data['hostname'] ?? null) !== $hostname
            || ! is_int($data['observedAt'] ?? null) || abs(time() - $data['observedAt']) > 300
            || ! is_array($data['sites'] ?? null) || ! array_is_list($data['sites']) || count($data['sites']) > 500) {
            throw new DomainException('Invalid snapshot.');
        }
        $fields = ['record', 'primary', 'domains', 'localStatus', 'php', 'database', 'wordpress', 'activeReleasePrefix',
            ...self::COUNTS, ...self::TIMES];
        $records = [];
        foreach ($data['sites'] as $site) {
            if (! is_array($site) || count($site) !== count($fields) || array_diff($fields, array_keys($site))
                || ! is_array($site['domains']) || ! array_is_list($site['domains']) || count($site['domains']) > 256
                || ! in_array($site['record'], $site['domains'], true) || ! in_array($site['primary'], $site['domains'], true)
                || ! in_array($site['localStatus'], ['deployed', 'prepared', 'route_configured'], true)
                || ! is_bool($site['wordpress']) || ! in_array($site['database'], [null, 'mysql'], true)
                || ($site['php'] !== null && (! is_string($site['php']) || ! preg_match('/^\d{1,2}\.\d{1,2}(?:\.\d{1,3})?$/D', $site['php'])))
                || ($site['activeReleasePrefix'] !== null && (! is_string($site['activeReleasePrefix']) || ! preg_match('/^[0-9a-f]{12}$/D', $site['activeReleasePrefix'])))
                || ($site['localStatus'] === 'deployed') !== ($site['activeReleasePrefix'] !== null)) {
                throw new DomainException('Invalid site summary.');
            }
            foreach ($site['domains'] as $domain) {
                if (! is_string($domain) || ! str_contains($domain, '.') || strlen($domain) > 253
                    || ! filter_var($domain, FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME) || filter_var($domain, FILTER_VALIDATE_IP)) {
                    throw new DomainException('Invalid domain.');
                }
            }
            if (isset($records[$site['record']])) {
                throw new DomainException('Duplicate site.');
            }
            $records[$site['record']] = true;
            foreach (self::COUNTS as $key) {
                if ($site[$key] !== null && (! is_int($site[$key]) || $site[$key] < 0 || $site[$key] > 1000000)) {
                    throw new DomainException('Invalid count.');
                }
            }
            foreach (self::TIMES as $key) {
                $value = $site[$key];
                if ($value !== null && (! is_string($value) || strlen($value) !== 25 || ($time = strtotime($value)) === false
                    || gmdate('c', $time) !== $value)) {
                    throw new DomainException('Invalid timestamp.');
                }
            }
        }

        return $data;
    }
}
