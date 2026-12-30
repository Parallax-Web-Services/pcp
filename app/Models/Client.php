<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsTo;

class Client extends Model
{
    protected $table = 'pcp_clients';

    protected $primaryKey = 'user_id';

    public $incrementing = false;

    protected $casts = [
        'hosting' => 'array', 'builders' => 'array', 'file_domains' => 'array',
        'temporary_until' => 'datetime', 'session_version' => 'integer',
    ];

    public function user(): BelongsTo
    {
        return $this->belongsTo(Operator::class, 'user_id');
    }

    public function expired(): bool
    {
        return $this->temporary_until?->isPast() ?? false;
    }

    public function status(): string
    {
        return match (true) {
            ! $this->user->is_active => 'Disabled',
            $this->expired() => 'Expired',
            $this->temporary_until !== null => 'Pending',
            default => 'Active',
        };
    }
}
