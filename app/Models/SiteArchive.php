<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;
use Illuminate\Database\Eloquent\SoftDeletes;
use Illuminate\Validation\ValidationException;

class SiteArchive extends Model
{
    // Deleted entries still suppress discovery from the host until explicitly re-added.
    use SoftDeletes;

    public $timestamps = false;

    protected $casts = ['archived_at' => 'datetime'];

    public static function checkDestinations(array $domains): void
    {
        $entry = static::withTrashed()->whereIn('domain', $domains)->first();
        if ($entry) {
            $action = $entry->trashed() ? 'Add the site again' : 'Restore the archived site';
            throw ValidationException::withMessages(['destination' => "$action before importing $entry->domain."]);
        }
    }

    public function site(): BelongsTo
    {
        return $this->belongsTo(Site::class, 'domain', 'domain');
    }

    public function operator(): BelongsTo
    {
        return $this->belongsTo(Operator::class, 'archived_by');
    }
}
