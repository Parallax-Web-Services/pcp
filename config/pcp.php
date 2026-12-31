<?php

return [
    'oauth_redirect_uris' => env('PCP_OAUTH_REDIRECT_URIS', ''),
    'action_socket' => env('PCP_ACTION_SOCKET'),
    'launch_key_file' => env('PCP_LAUNCH_KEY_FILE', '/etc/parallax-cp/launch.key'),
    'hostname' => env('PCP_PUBLIC_HOST'),
    'directory' => env('PCP_DIRECTORY_FILE', '/etc/parallax-cp/directory.json'),
    'gateway' => env('PCP_GATEWAY'),
    'receipts' => env('PCP_HOST_RECEIPTS', '/var/lib/parallax-cp-host/status'),
    'transfers' => env('PCP_TRANSFER_SPOOL', '/var/spool/parallax-cp-transfers'),
    'connections' => env('PCP_TRANSFER_CONNECTIONS', '/etc/parallax-cp/transfer-connections'),
    'socket' => env('PCP_OPS_SOCKET', '/run/parallax-cp-ops.sock'),
    'native_socket' => env('PCP_NATIVE_OPS_SOCKET'),
];
