<?php

use App\Models\Operator;

return [
    'defaults' => ['guard' => 'web', 'passwords' => 'users'],
    'guards' => ['web' => ['driver' => 'session', 'provider' => 'operators']],
    'providers' => ['operators' => ['driver' => 'pcp', 'model' => Operator::class]],
];
