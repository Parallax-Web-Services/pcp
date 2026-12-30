<?php
/** Exercise the real Laravel services and snapshot route using only disposable SQLite and request objects. */

use App\Http\Controllers\NodeController;
use App\Models\Operator;
use App\Services\McpInventory;
use Illuminate\Contracts\Console\Kernel;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\File;
use Illuminate\Support\ViewErrorBag;

require __DIR__.'/../vendor/autoload.php';

function verifyFleet(bool $value, string $reason): void
{
    if (! $value) {
        throw new RuntimeException($reason);
    }
}

function denyFleet(callable $action): void
{
    try {
        $action();
    } catch (DomainException) {
        return;
    }
    throw new RuntimeException('Expected access or validation error.');
}

$dir = sys_get_temp_dir().'/pcp-fleet-'.bin2hex(random_bytes(8));
mkdir($dir, 0700);
mkdir($dir.'/framework/views', 0700, true);
mkdir($dir.'/framework/cache/data', 0700, true);
mkdir($dir.'/receipts');
$app = require __DIR__.'/../bootstrap/app.php';
$app->useStoragePath($dir);
$app->make(Kernel::class)->bootstrap();
set_exception_handler(static function (Throwable $error) {
    fwrite(STDERR, (string) $error."\n");
    exit(1);
});
register_shutdown_function(fn () => File::deleteDirectory($dir));
$local = 'panel.example.org';
$peer = 'peer.example.org';
config([
    'database.default' => 'fleet_fixture',
    'database.connections.fleet_fixture' => ['driver' => 'sqlite', 'database' => ':memory:', 'foreign_key_constraints' => true],
    'pcp.native_socket' => null, 'pcp.receipts' => $dir.'/receipts', 'pcp.hostname' => $local,
    'pcp.directory' => $dir.'/missing.json', 'view.compiled' => $dir.'/framework/views',
    'cache.default' => 'array', 'app.key' => 'base64:'.base64_encode(random_bytes(32)), 'session.driver' => 'array',
]);
verifyFleet(DB::connection()->getDatabaseName() === ':memory:', 'Test database must be isolated.');
foreach (glob(__DIR__.'/../database/migrations/*.php') as $file) {
    (require $file)->up();
}
foreach (['operator', 'client'] as $name) {
    DB::table('pcp_operators')->insert(['username' => $name, 'password' => 'unused', 'is_active' => true, 'is_staff' => $name === 'operator']);
}
$staff = Operator::findOrFail(1);
$client = Operator::findOrFail(2);
DB::table('pcp_clients')->insert(['user_id' => 2, 'name' => 'Client', 'hosting' => '["store.test"]', 'builders' => '["other.test"]']);
foreach ([$local, $peer] as $name) {
    DB::table('cloud_nodes')->insert(['hostname' => $name, 'addresses' => '["192.0.2.1"]']);
}
foreach (['store.test', 'other.test', 'archived.test', 'only-directory.test'] as $name) {
    DB::table('panel_site')->insert(['domain' => $name, 'aliases' => '[]', 'requested_php' => '8.3', 'updated_at' => now()]);
}
DB::table('site_archives')->insert(['domain' => 'archived.test', 'archived_at' => now()]);
DB::table('site_domains')->insert(['site' => 'store.test', 'hostname' => 'primary.test', 'is_primary' => true]);
DB::table('site_domains')->insert(['site' => 'store.test', 'hostname' => 'alias.example.org']);
DB::table('site_destinations')->insert(['domain' => 'store.test', 'node' => $peer, 'title' => 'Exact store title']);
$release = str_repeat('a', 40);
$receipt = [
    'user' => 'private-user', 'domain' => 'store.test', 'php' => '8.3', 'active' => $release,
    'releases' => [['sha' => $release, 'installed' => '2026-12-12T05:00:00+00:00'], ['sha' => str_repeat('b', 64)],
        ['sha' => 'private-malformed']],
    'certificate_expires' => 'Dec 30 11:00:00 2027 GMT', 'wordpressPrefix' => 'private-prefix',
    'schedules' => [['name' => 'cleanup', 'script' => 'private-script', 'arguments' => 'private-argument'], ['name' => 'private-job;']],
    'restored_schedules' => [], 'backups' => ['private-backup'],
];
file_put_contents($dir.'/receipts/store.test.json', json_encode($receipt));
file_put_contents($dir.'/receipts/archived.test.json', json_encode($receipt));
$api = app(McpInventory::class);
$visible = $api->visibleSites($client, ['store.test', 'other.test']);
verifyFleet(array_keys($visible) === ['store.test'] && $visible['store.test']['primary'] === 'primary.test', 'Grants must match stable records.');
verifyFleet($api->visibleSites($staff, []) === [] && $api->visibleSites($client, ['other.test']) === [], 'Token restriction lost.');
denyFleet(fn () => $api->call($client, 'pcp_fleet_overview', []));
denyFleet(fn () => $api->call($staff, 'pcp_fleet_overview', [], ['store.test']));
denyFleet(fn () => $api->call($staff, 'pcp_list_servers', [], ['store.test']));
denyFleet(fn () => $api->call($staff, 'pcp_check_destination', ['domain' => 'primary.test', 'refresh' => 'true']));
$target = $api->call($staff, 'pcp_get_site', ['domain' => 'STORE.test.']);
verifyFleet($target['destination']['node'] === $peer && $target['destination']['title'] === 'Exact store title', 'Alias expectation was lost.');
verifyFleet($target['activeRelease'] === $release && $target['releases'] === [$release, str_repeat('b', 64)]
    && $target['scheduledJobs'] === ['cleanup'] && ! str_contains(json_encode($target), 'private-'), 'Unsafe or missing deployment detail.');
foreach ([$api->call($client, 'pcp_get_site', ['domain' => 'primary.test']), $api->call($staff, 'pcp_list_sites', [])] as $summary) {
    verifyFleet(! str_contains(json_encode($summary), $release) && ! str_contains(json_encode($summary), 'cleanup'), 'Sensitive deployment detail leaked.');
}
for ($i = 0; $i < 10; $i++) {
    $api->call($staff, 'pcp_check_destination', ['domain' => 'primary.test', 'refresh' => true]);
}
denyFleet(fn () => $api->call($staff, 'pcp_check_destination', ['domain' => 'store.test', 'refresh' => true]));
$clientCheck = $api->call($client, 'pcp_check_destination', ['domain' => 'store.test', 'refresh' => true]);
verifyFleet(! isset($clientCheck['destination']['node']), 'Client saw a node.');
// Seed exact-name evidence. The fleet read must never trigger any public DNS lookups.
$payload = ['name' => 'alias.example.org', 'target' => ['node' => $local, 'redirect' => null, 'title' => null],
    'nodes' => [$local => ['192.0.2.1'], $peer => ['192.0.2.1']]];
Cache::put('pcp.destination.v2.'.hash('sha256', json_encode($payload)), [
    'state' => 'resolved', 'checkedAt' => gmdate('c', time() - 15), 'addresses' => ['192.0.2.1'],
    'destination' => $payload['target'] + ['status' => 'shared', 'matches' => $payload['nodes'], 'shared' => true,
        'confidence' => 'shared_address', 'https' => [['certificateExpiresAt' => '2027-01-30T00:00:00+00:00']]],
], 300);
$overview = fn () => collect($api->call($staff, 'pcp_fleet_overview', [])['servers'])->keyBy('hostname');
$servers = $overview();
$report = $servers[$local];
verifyFleet($report['shared'] && count($report['sites']) === 1, 'Directory-only or archived site shown as hosted.');
verifyFleet($report['sites'][0]['activeReleasePrefix'] === str_repeat('a', 12) && $report['sites'][0]['backupCount'] === 1
    && $report['sites'][0]['scheduleCount'] === 2 && $report['services']['mysqlDatabases'] === 1
    && $report['sites'][0]['previewCertificateExpiresAt'] === '2027-12-30T11:00:00+00:00', 'Host evidence is missing.');
verifyFleet($servers[$peer]['sites'] === null && $servers[$peer]['expectedDomains'] === ['store.test']
    && $servers[$peer]['observedDomains'] === ['alias.example.org'], 'Expectation, observation or placement conflated.');
verifyFleet($report['checks'][0]['earliestCertificateExpiry'] === '2027-01-30T00:00:00+00:00', 'Public certificate evidence missing.');
verifyFleet(! str_contains(json_encode($servers), 'private-'), 'Private receipt data leaked.');
$clientCheck = $api->call($client, 'pcp_check_destination', ['domain' => 'alias.example.org']);
verifyFleet($clientCheck['cached'] && $clientCheck['ageSeconds'] >= 15 && $clientCheck['freshnessSeconds'] === 300
    && ! isset($clientCheck['destination']['matches']) && ! str_contains(json_encode($clientCheck), $peer), 'Client access or freshness issue.');

$issue = function () use ($peer) {
    verifyFleet(Artisan::call('pcp:fleet-key', ['hostname' => $peer]) === 0, 'Could not issue peer credential.');

    return json_decode(Artisan::output(), true, 5, JSON_THROW_ON_ERROR)['token'];
};
$token = $issue();
DB::table('cloud_nodes')->where('hostname', $peer)->update(['token_hash' => hash('sha256', str_repeat('b', 64))]);
config(['pcp.hostname' => $peer]);
verifyFleet(Artisan::call('pcp:fleet-export', ['operator' => 'operator']) === 0, 'Could not export peer report.');
$body = json_decode(Artisan::output(), true, 8, JSON_THROW_ON_ERROR);
verifyFleet(! str_contains(json_encode($body), 'private-'), 'Peer export leaked raw fields.');
config(['pcp.hostname' => $local]);
$post = function ($token, $report, $scheme = 'https') use ($local, $app) {
    $request = Request::create($scheme.'://'.$local.'/cloud/fleet/snapshot', 'POST', [], [], [], [
        'CONTENT_TYPE' => 'application/json', 'HTTP_ACCEPT' => 'application/json', 'HTTP_X_PCP_SNAPSHOT_TOKEN' => $token,
    ], json_encode($report));

    return $app->make(Illuminate\Contracts\Http\Kernel::class)->handle($request)->getStatusCode();
};
verifyFleet($post($token, $body, 'http') === 404, 'Unencrypted report accepted.');
verifyFleet($post(str_repeat('b', 64), $body) === 404, 'Read-only directory token allowed a snapshot upload.');
$bad = $body;
$bad['sites'][0]['password'] = 'must never persist';
verifyFleet($post($token, $bad) === 422, 'Raw receipt accepted.');
verifyFleet($post($token, ['hostname' => $local] + $body) === 422, 'Peer overwrote local server.');
verifyFleet($post($token, ['observedAt' => time() - 3600] + $body) === 422, 'Stale upload accepted.');
verifyFleet($post($token, $body) === 204 && $post($token, $body) === 409, 'Report was lost or replayed.');
verifyFleet($overview()[$peer]['source'] === 'peer_snapshot', 'Report not surfaced.');
DB::table('fleet_snapshots')->update(['observed_at' => time() - 901]);
verifyFleet($overview()[$peer]['stale'] === true, 'Old report should be visibly stale.');
Auth::setUser($staff);
view()->share('errors', new ViewErrorBag);
$html = app(NodeController::class)->index()->render();
verifyFleet(str_contains($html, 'Stale report') && str_contains($html, 'Preview TLS expiry') && ! str_contains($html, 'private-'), 'Server page incomplete.');
$rotated = $issue();
verifyFleet($post($token, $body) === 404 && $post($rotated, $body) === 204, 'Credential rotation failed.');
DB::table('cloud_nodes')->where('hostname', $peer)->delete();
verifyFleet(DB::table('fleet_snapshots')->count() === 0 && $post($rotated, $body) === 404, 'Peer report survived node deletion.');
config(['pcp.receipts' => $dir.'/missing']);
verifyFleet($overview()[$local]['sites'] === null && $overview()[$local]['source'] === 'local_unavailable', 'Missing receipts cannot imply zero hosted sites.');
echo "Fleet and exact destination checks passed.\n";
