<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Relations\HasOne;
use Illuminate\Foundation\Auth\User as Authenticatable;

class Operator extends Authenticatable
{
    protected $table = 'pcp_operators';

    public $timestamps = false;

    protected $hidden = ['password', 'remember_token'];

    protected $casts = ['is_active' => 'boolean', 'is_staff' => 'boolean'];

    public function client(): HasOne
    {
        return $this->hasOne(Client::class, 'user_id');
    }

    public function canManageFiles(string $domain): bool
    {
        return $this->is_staff || (in_array($domain, $this->client?->hosting ?? [], true)
            && in_array($domain, $this->client?->file_domains ?? [], true));
    }
}
