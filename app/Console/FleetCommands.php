<?php

use App\Models\Operator;
use App\Services\FleetInventory;
use App\Services\FleetSnapshot;
use App\Services\McpInventory;
use App\Services\NodeDirectory;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;

Artisan::command('pcp:fleet-key {hostname} {--revoke}', function (NodeDirectory $directory) {
    $hostname = strtolower($this->argument('hostname'));
    if ($this->option('revoke')) {
        DB::table('fleet_snapshots')->where('hostname', $hostname)->delete();
        $this->info('Removed this peer’s snapshot and reporting access.');

        return 0;
    }
    if ($directory->follower() || ! $directory->local() || $directory->local() === $hostname
        || DB::table('cloud_nodes')->whereIn('hostname', [$directory->local(), $hostname])->count() !== 2) {
        $this->error('Run on the directory server for a registered peer. Register both hostnames first.');

        return 1;
    }
    $token = bin2hex(random_bytes(32));
    DB::table('fleet_snapshots')->updateOrInsert(['hostname' => $hostname], [
        'token_hash' => hash('sha256', $token), 'observed_at' => null, 'sites' => null,
    ]);
    $this->line(json_encode(['directory' => $directory->local(), 'hostname' => $hostname, 'token' => $token], JSON_THROW_ON_ERROR));

    return 0;
})->purpose('Issue or revoke a peer’s write-only fleet snapshot credential');

Artisan::command('pcp:fleet-export {operator : Active operator username}', function (
    McpInventory $inventory, FleetInventory $fleet, FleetSnapshot $snapshots
) {
    $operator = Operator::where('username', $this->argument('operator'))->where('is_active', true)->where('is_staff', true)->first();
    if (! $operator) {
        $this->error('Choose an active operator.');

        return 1;
    }
    try {
        $this->line($snapshots->export($fleet->localSites($inventory->visibleSites($operator))));
    } catch (DomainException $error) {
        $this->error($error->getMessage());

        return 1;
    }

    return 0;
})->purpose('Print sanitized local hosting summaries for a trusted directory server');
