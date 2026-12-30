<?php

// PHP-FPM loads this only for a private WordPress site, before WordPress initializes its hooks.
if (getenv('PCP_PRIVATE_PREVIEW') !== '1') {
    return;
}

$GLOBALS['wp_filter']['jetpack_is_staging_site'][99][] = [
    'function' => '__return_true',
    'accepted_args' => 0,
];
$GLOBALS['wp_filter']['option_jetpack_active_modules'][99][] = [
    'function' => static function ($modules) {
        if (!is_array($modules)) {
            return $modules;
        }
        return array_values(array_diff($modules, ['photon', 'photon-cdn', 'stats']));
    },
    'accepted_args' => 1,
];
$GLOBALS['wp_filter']['pre_wp_mail'][99][] = [
    'function' => '__return_false',
    'accepted_args' => 0,
];
