<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;
use Illuminate\Support\Str;

class ImportBatch extends Model
{
    protected $table = 'panel_importbatch';

    public $incrementing = false;

    public $timestamps = false;

    protected $keyType = 'string';

    protected $fillable = ['fingerprint', 'document'];

    protected $casts = [
        'document' => 'array', 'reviewed_checks' => 'array',
        'created_at' => 'immutable_datetime', 'applied_at' => 'immutable_datetime',
    ];

    protected static function booted(): void
    {
        static::creating(function (self $batch) {
            $batch->id = str_replace('-', '', (string) Str::uuid());
            $batch->created_at = now();
            $batch->reviewed_checks = [];
        });
    }

    public function getRouteKey(): string
    {
        return preg_replace('/^(.{8})(.{4})(.{4})(.{4})(.{12})$/', '$1-$2-$3-$4-$5', $this->id);
    }

    public function resolveRouteBinding($value, $field = null)
    {
        return static::find(str_replace('-', '', $value));
    }

    public function checksFor(array $row): array
    {
        $checks = $row['checklist'] ?: self::defaultChecks();
        $saved = $this->reviewed_checks[$row['domain']] ?? null;
        if ($saved !== null) {
            foreach ($checks as &$check) {
                $check['verified'] = in_array($check['id'], $saved, true);
            }
            unset($check);
        }

        return $checks;
    }

    public function siteRow(string $domain): array
    {
        $row = collect($this->document['sites'])->firstWhere('domain', $domain);
        abort_unless($row, 404);
        return $row;
    }

    public static function siteIdentity(array $row): string
    {
        return hash('sha256', json_encode([$row['sourceAccount'], $row['documentRoot'], $row['filesRoot'],
            $row['aliases'], $row['sourceAddresses'], $row['accountDatabases']], JSON_THROW_ON_ERROR));
    }

    public static function choiceVersion(array $row): string
    {
        return hash('sha256', self::siteIdentity($row).json_encode($row['decision'], JSON_THROW_ON_ERROR));
    }

    public function updateRow(string $domain, callable $change): void
    {
        $document = $this->document;
        foreach ($document['sites'] as $index => $row) {
            if ($row['domain'] === $domain) {
                $document['sites'][$index] = $change($row);
                $this->document = $document;
                $this->save();
                return;
            }
        }
        abort(404);
    }

    public function refreshInventory(array $incoming): void
    {
        $previous = $this->document;
        if (new \DateTimeImmutable($incoming['createdAt']) < new \DateTimeImmutable($previous['createdAt'])) {
            return;
        }
        $old = array_column($previous['sites'], null, 'domain');
        foreach ($incoming['sites'] as &$row) {
            $prior = $old[$row['domain']] ?? null;
            if (! $prior) {
                continue;
            }
            if (self::siteIdentity($prior) !== self::siteIdentity($row)) {
                $row['decision'] = ['action' => 'review', 'databaseMode' => 'auto', 'databases' => []];
                continue;
            }
            $row['decision'] = $prior['decision'];
            if (isset($prior['dns']) && (! isset($row['dns']) || strtotime($prior['dns']['checkedAt']) > strtotime($row['dns']['checkedAt']))) {
                $row['dns'] = $prior['dns'];
            }
        }
        unset($row);
        if (array_map(fn ($row) => [$row['domain'], $row['decision']], $previous['sites']) !==
            array_map(fn ($row) => [$row['domain'], $row['decision']], $incoming['sites'])) {
            $this->applied_at = null;
        }
        $this->document = $incoming;
        $this->save();
    }

    private static function defaultChecks(): array
    {
        return once(function () {
            $defaults = json_decode(file_get_contents(base_path('panel/migration-checks.json')), true, flags: JSON_THROW_ON_ERROR);
            $checks = [];
            foreach ($defaults as $id => $task) {
                $checks[] = ['id' => $id, 'task' => $task, 'verified' => false];
            }

            return $checks;
        });
    }
}
