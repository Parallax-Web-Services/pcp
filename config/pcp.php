<?php

return [
    'hostname' => env('PCP_PUBLIC_HOST'),
    'gateway' => env('PCP_GATEWAY'),
    'receipts' => env('PCP_HOST_RECEIPTS', '/var/lib/parallax-cp-host/status'),
    'socket' => env('PCP_OPS_SOCKET', '/run/parallax-cp-ops.sock'),
];
