<?php

namespace App\Services;

use DomainException;
use Illuminate\Support\Facades\DB;

final class HedwigStatus
{
    public const KINDS = [
        'submitted' => 'SMTP submission', 'received' => 'Received', 'queued' => 'Queued', 'sent' => 'Remote accepted',
        'deferred' => 'Deferred', 'bounced' => 'Bounced', 'rejected' => 'Rejected',
        'expired' => 'Expired', 'removed' => 'Removed',
    ];

    public const REASONS = [
        'timeout' => 'Connection timed out', 'refused' => 'Connection refused',
        'unresolved' => 'Host not found', 'tls' => 'TLS error', 'quota' => 'Mailbox quota',
        'blocked' => 'Recipient policy',
    ];

    public static function lookup(string $address): string
    {
        return hash_hmac('sha256', strtolower(trim($address)), config('app.key'));
    }

    public function read(): array
    {
        $row = DB::table('hedwig_status')->where('host', config('hedwig.host'))->first();
        if (!$row) {
            return ['state' => 'disconnected', 'checked' => null];
        }
        if ($row->checked < time() - 300) {
            return ['state' => 'stale', 'checked' => $row->checked];
        }

        return ['checked' => $row->checked] + json_decode($row->metrics, true, flags: JSON_THROW_ON_ERROR);
    }

    public function ingest(array $data): int
    {
        $host = config('hedwig.host');
        $checked = $data['checked'] ?? null;
        $state = $data['relay'] ?? null;
        if (($data['version'] ?? null) !== 1 || ($data['host'] ?? null) !== $host
            || !is_int($checked) || abs($checked - time()) > 300
            || !in_array($state, ['running', 'absent', 'stopped', 'unknown'], true)
            || !is_array($data['events'] ?? null) || count($data['events']) > 20000) {
            throw new DomainException();
        }
        $disk = $this->metrics($data['disk'], ['free', 'total']);
        if ($disk['total'] === 0 || $disk['free'] > $disk['total']) {
            throw new DomainException();
        }
        $disk['spool'] = ($data['disk']['spool'] ?? false) === true;
        $disk['percent'] = round(100 * (1 - $disk['free'] / $disk['total']));
        $queue = null;
        if ($state === 'running') {
            $queue = $this->metrics($data['queue'], ['messages', 'deferred', 'oldest_seconds']);
            if ($queue['deferred'] > $queue['messages']) {
                throw new DomainException();
            }
        }
        $journal = ($data['journal'] ?? false) === true;
        $through = $data['through'] ?? $checked;
        if (!is_int($through) || $through > $checked || $through < 1) {
            throw new DomainException();
        }
        $metrics = json_encode(compact('state', 'disk', 'queue', 'journal', 'through'), JSON_THROW_ON_ERROR);

        return DB::transaction(function () use ($data, $host, $checked, $metrics, $journal, $through) {
            $table = DB::table('hedwig_status')->where('host', $host);
            $previous = $table->first();
            if ($previous && $previous->checked > $checked) {
                throw new DomainException();
            }
            $count = 0;
            foreach ($data['events'] as $item) {
                $row = $this->event($item, $host, $checked);
                $count += DB::table('hedwig_events')->insertOrIgnore($row);
            }
            DB::table('hedwig_status')->updateOrInsert(['host' => $host], [
                'checked' => $checked, 'metrics' => $metrics,
                'journal_at' => $journal ? max($through, $previous?->journal_at ?? 0) : $previous?->journal_at,
            ]);
            self::prune();

            return $count;
        });
    }

    public static function prune(): void
    {
        DB::table('hedwig_events')->where('at', '<', (time() - 30 * 86400) * 1000000)->delete();
    }

    private function metrics(array $source, array $keys): array
    {
        $result = [];
        foreach ($keys as $key) {
            if (!is_int($source[$key] ?? null) || $source[$key] < 0) {
                throw new DomainException();
            }
            $result[$key] = $source[$key];
        }

        return $result;
    }

    private function event(array $item, string $host, int $checked): array
    {
        $at = $item['at'] ?? null;
        $kind = $item['kind'] ?? '';
        $queue = $item['queue'] ?? '';
        if (!is_int($at) || $at < 1 || $at > ($checked + 1) * 1000000
            || !isset(self::KINDS[$kind]) || !preg_match('/^[A-Za-z0-9]{5,32}$/D', $queue)) {
            throw new DomainException();
        }
        $row = compact('host', 'at', 'kind', 'queue');
        foreach (['sender', 'recipient'] as $role) {
            $address = $item[$role] ?? '';
            if (is_string($address) && filter_var($address, FILTER_VALIDATE_EMAIL)) {
                $row[$role.'_domain'] = strtolower(substr(strrchr($address, '@'), 1));
                $row[$role.'_hash'] = self::lookup($address);
            }
        }
        foreach (['message' => '/^[A-Za-z0-9._+%-]{1,128}@[A-Za-z0-9.-]{1,125}$/D',
            'relay' => '/^[A-Za-z0-9.-]{1,253}$/D', 'code' => '/^[245]\d\d$/D',
            'dsn' => '/^[245]\.\d{1,3}\.\d{1,3}$/D'] as $field => $pattern) {
            if (is_string($item[$field] ?? null) && preg_match($pattern, $item[$field])) {
                $row[$field] = $item[$field];
            }
        }
        if (isset(self::REASONS[$item['reason'] ?? ''])) {
            $row['reason'] = $item['reason'];
        }
        foreach (['size', 'delay_ms'] as $field) {
            if (isset($item[$field])) {
                $row += $this->metrics($item, [$field]);
            }
        }
        $row['fingerprint'] = hash('sha256', json_encode($row, JSON_THROW_ON_ERROR));
        if ($queue === 'NOQUEUE') {
            $row['queue'] = 'reject-'.substr($row['fingerprint'], 0, 20);
        }

        return $row;
    }
}
