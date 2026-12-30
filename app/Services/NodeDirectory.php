<?php

namespace App\Services;

use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Symfony\Component\Process\Exception\ProcessTimedOutException;
use Symfony\Component\Process\Process;

class NodeDirectory
{
    public function local(): ?string
    {
        $name = strtolower(rtrim((string) config('pcp.hostname'), '.'));

        return SiteDns::publicName($name) ? $name : null;
    }

    public function follower(): bool
    {
        return is_file(config('pcp.directory'));
    }

    /** A missing remote directory must never silently fall back to local assignments. */
    public function nodes(bool $refresh = false): ?array
    {
        if (! $this->follower()) {
            return DB::table('cloud_nodes')->orderBy('hostname')->pluck('addresses', 'hostname')
                ->map(fn ($ips) => json_decode($ips, true, flags: JSON_THROW_ON_ERROR))->all();
        }

        $path = config('pcp.directory');
        $key = 'pcp.nodes.'.hash('sha256', $path.'|'.filemtime($path));
        if (! $refresh && ($cached = Cache::get($key))) {
            return $cached['nodes'];
        }

        $process = new Process(['/usr/bin/python3', '-I', base_path('bin/pcp-nodes'), '--json', '--config', $path]);
        try {
            $process->setTimeout(6)->run();
            $nodes = $process->isSuccessful() ? json_decode($process->getOutput(), true) : null;
        } catch (ProcessTimedOutException) {
            $nodes = null;
        }
        Cache::put($key, ['nodes' => $nodes], $nodes ? 300 : 30);

        return $nodes;
    }

    public function target(string $domain): array
    {
        $saved = DB::table('site_destinations')->where('domain', $domain)->first();

        return ['node' => $saved->node ?? $this->local(), 'redirect' => $saved->redirect ?? null, 'title' => $saved->title ?? null];
    }
}
