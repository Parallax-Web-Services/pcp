<?php

namespace App\Auth;

use Illuminate\Auth\EloquentUserProvider;
use Illuminate\Contracts\Auth\Authenticatable;

class OperatorProvider extends EloquentUserProvider
{
    public function validateCredentials(Authenticatable $user, #[\SensitiveParameter] array $credentials)
    {
        $hash = $user->getAuthPassword();
        if (! str_starts_with($hash, 'pbkdf2_sha256$')) {
            return str_starts_with($hash, '$argon2id$') && parent::validateCredentials($user, $credentials);
        }

        // Existing operators keep their credentials. Laravel upgrades the hash on a successful login.
        $parts = explode('$', $hash);
        if (count($parts) !== 4 || ! ctype_digit($parts[1]) || (int) $parts[1] < 1 || (int) $parts[1] > 10000000) {
            return false;
        }
        $raw = hash_pbkdf2('sha256', $credentials['password'], $parts[2], (int) $parts[1], 32, true);

        return hash_equals($parts[3], base64_encode($raw));
    }
}
