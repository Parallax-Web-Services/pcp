<?php

return [
    'key_file' => env('PCP_HEDWIG_KEY_FILE', '/etc/parallax-cp/hedwig.key'),
    'host' => env('PCP_HEDWIG_HOST', 'alpha.parallaxws.com'),
    'identity' => env('PCP_HEDWIG_IDENTITY', 'hedwig.parallaxws.com'),
    'address' => env('PCP_HEDWIG_IPV4', '66.206.17.74'),
    'domain' => env('PCP_HEDWIG_DOMAIN', 'klaxon.report'),
    'selector' => env('PCP_HEDWIG_SELECTOR', 'hedwig'),
];
