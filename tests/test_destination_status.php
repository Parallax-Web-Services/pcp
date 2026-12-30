<?php

use App\Services\SiteDns;

require __DIR__.'/../vendor/autoload.php';

$local = 'one.example.org';
$peer = 'two.example.org';
$here = [$local => ['192.0.2.1']];
$away = [$peer => ['192.0.2.2']];
$shared = $here + [$peer => $here[$local]];

// Client responses retain the classification after the controller removes directory names.
foreach ([
    ['site_match', $local, $here, 'site_match'],
    ['site_match', $local, $shared, 'site_match'],
    ['match', $local, $here, 'match'],
    ['match', $local, $shared, 'shared'],
    ['redirect', $local, $shared, 'redirect'],
    ['redirect', $peer, $away, 'peer_redirect'],
    ['match', $peer, $away, 'peer_match'],
    ['site_match', $peer, $away, 'peer_match'],
    ['redirect', $peer, $shared, 'shared'],
    ['site_match', $peer, $shared, 'shared'],
    ['redirect_mismatch', $peer, $away, 'redirect_mismatch'],
    ['https_error', $local, $here, 'https_error'],
    ['partial', $local, $here, 'partial'],
    ['unknown', null, [], 'unknown'],
    ['site_match', null, [], 'unverified'],
    ['match', $local, $away, 'unverified'],
] as [$status, $node, $matches, $expected]) {
    $actual = SiteDns::displayStatus(compact('status', 'node', 'matches'), $local);
    if ($actual !== $expected) {
        throw new RuntimeException("Expected $expected for $status on $node, got $actual.");
    }
}

if (SiteDns::displayStatus(['status' => 'match', 'node' => $local, 'matches' => $here], null) !== 'unverified') {
    throw new RuntimeException('A missing local hostname must not result in a local success.');
}

echo "Destination status checks passed.\n";
