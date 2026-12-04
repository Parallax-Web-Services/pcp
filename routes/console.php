<?php

use App\Models\Operator;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Hash;

Artisan::command('pcp:bootstrap-operator', function () {
    if (Operator::where('username', 'operator')->exists()) {
        return 0;
    }
    $password = trim((string) fgets(STDIN));
    if (strlen($password) < 24) {
        $this->error('Supply the generated initial password on standard input.');

        return 1;
    }
    $user = new Operator;
    $user->username = 'operator';
    $user->password = Hash::make($password);
    $user->is_active = $user->is_staff = true;
    $user->save();

    return 0;
})->purpose('Create the initial operator for a new installation');
