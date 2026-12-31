<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Concerns\HasUuids;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Support\Facades\Schema;
use Illuminate\Validation\ValidationException;

final class SiteLaunch extends Model
{
    use HasUuids;

    protected $casts = ['addresses' => 'array', 'aliases' => 'array', 'next_at' => 'datetime'];
    protected $hidden = ['lease', 'token'];

    public static function forSite(string $domain): ?self
    {
        return static::where('domain', $domain)->first();
    }

    // Called inside the same transaction as any domain or archive change.
    public static function beforeChange(string $domain, bool $archive = false): void
    {
        if (! Schema::hasTable('site_launches') || ! ($launch = self::forSite($domain))) {
            return;
        }
        if ($launch->status === 'live') {
            return;
        }
        if ($archive && in_array($launch->status, ['waiting_release', 'queued', 'waiting_dns', 'failed'], true)) {
            $launch->delete();
            return;
        }
        throw ValidationException::withMessages(['domain' => 'Cancel the pending HTTPS setup first or wait for the current check to finish.']);
    }
}
