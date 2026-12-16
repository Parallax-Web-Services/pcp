<?php

namespace App\Models;

use Illuminate\Foundation\Auth\User as Authenticatable;

class Operator extends Authenticatable
{
    protected $table = 'pcp_operators';

    public $timestamps = false;

    protected $hidden = ['password', 'remember_token'];

    protected $casts = ['is_active' => 'boolean', 'is_staff' => 'boolean'];
}
