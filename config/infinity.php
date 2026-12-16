<?php

// An operator grants a PCP login access to one installed Infinity workspace.
return [
    'root' => env('PCP_INFINITY_ROOT'),
    'data' => env('PCP_INFINITY_DATA', env('PCP_INFINITY_ROOT')),
    'operator' => env('PCP_INFINITY_OPERATOR'),
    'team' => env('PCP_INFINITY_TEAM'),
    'public_url' => env('PCP_INFINITY_PUBLIC_URL'),
    'studio_path' => '/infinity/studio',
];
