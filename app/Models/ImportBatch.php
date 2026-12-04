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
