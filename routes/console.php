<?php

use App\Models\Operator;
use App\Services\GitHubDeployments;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Hash;

Artisan::command('pcp:github-poll', function (GitHubDeployments $deployments) {
    $failed = false;
    foreach (DB::table('github_deployments')->where('automatic', true)->orderBy('domain')->pluck('domain') as $domain) {
        try {
            $deployments->poll($domain);
        } catch (DomainException $error) {
            $this->error("$domain — ".$error->getMessage());
            $failed = true;
        }
    }

    return $failed ? 1 : 0;
})->purpose('Check GitHub branches opted into automatic deployment');

Artisan::command('pcp:mcp-ssh {alias? : OpenSSH alias for health only}
    {--label= : Public label for a health-only alias}
    {--profile= : Local connection label from pcp-worker}
    {--revision= : Pin the client entry to a particular profile registration}', function () {
    try {
        $label = $this->option('profile');
        if ($label !== null) {
            $profile = App\Services\SshProfile::load($label);
            if ($this->argument('alias') !== null || $this->option('label') !== null
                || $this->option('revision') !== $profile->revision) {
                throw new App\Services\SshFailure('profile');
            }
        } else {
            if ($this->option('revision') !== null) {
                throw new App\Services\SshFailure('profile');
            }
            $profile = new App\Services\SshProfile($this->option('label') ?? 'ssh-host', (string) $this->argument('alias'));
        }
    } catch (DomainException $error) {
        fwrite(STDERR, $error->getMessage().PHP_EOL);

        return 1;
    }

    $transport = new Laravel\Mcp\Server\Transport\StdioTransport;
    $server = new App\Mcp\SshServer($transport, new App\Services\SshWorker($profile));
    $server->start();
    $transport->run();

    return 0;
})->purpose('Serve approved read-only diagnostics over MCP stdio for one SSH host');

Artisan::command('pcp:bootstrap-operator', function () {
    if (Operator::where('username', 'operator')->exists()) {
        return 0;
    }
    $password = trim((string) fgets(STDIN));
    if (strlen($password) < 24) {
        $this->error('Supply the generated initial password on standard input.');

        return 1;
    }
    $user = new Operator;
    $user->username = 'operator';
    $user->password = Hash::make($password);
    $user->is_active = $user->is_staff = true;
    $user->save();

    return 0;
})->purpose('Create the initial operator for a new installation');

Artisan::command('pcp:hedwig-sync {--ssh= : Dedicated mail host SSH alias} {--local : Check this host} {--stdin : Import one private snapshot}', function (App\Services\HedwigStatus $status) {
    $ssh = $this->option('ssh');
    if ((int) (bool) $ssh + (int) $this->option('local') + (int) $this->option('stdin') !== 1) {
        $this->error('Choose --local, --ssh=alias or --stdin.');
        return 1;
    }
    try {
        $status->prune();
        if ($this->option('stdin')) {
            $json = stream_get_contents(STDIN, 16777217);
        } else {
            $last = Illuminate\Support\Facades\DB::table('hedwig_status')->where('host', config('hedwig.host'))->value('journal_at');
            $since = max(time() - 30 * 86400, ($last ?? time() - 86400) - 1);
            $command = ['python3', base_path('host/hedwig.py'), '--since', (string) $since];
            if ($ssh) {
                $command[] = '--ssh='.$ssh;
            }
            $process = new Symfony\Component\Process\Process($command);
            $process->setTimeout(65)->mustRun();
            $json = $process->getOutput();
        }
        if (strlen($json) > 16777216) {
            throw new DomainException();
        }
        $count = $status->ingest(json_decode($json, true, 6, JSON_THROW_ON_ERROR));
        $this->info("HEDWIG status updated · $count new events");
        return 0;
    } catch (Throwable) {
        // An exception can contain journal data. Never print it or pass it to a logger.
        $this->error('HEDWIG sync failed. Check host identity, time, permissions and journal size.');
        return 1;
    }
})->purpose('Import HEDWIG host metrics and delivery events without sending mail');

Artisan::command('pcp:node-credentials {hostname}', function (App\Services\NodeDirectory $directory) {
    $name = strtolower($this->argument('hostname'));
    $nodes = Illuminate\Support\Facades\DB::table('cloud_nodes');
    if ($directory->follower() || ! $directory->local() || $name === $directory->local()
        || ! (clone $nodes)->where('hostname', $directory->local())->exists()) {
        $this->error('Run on the directory server with PCP_PUBLIC_HOST set and registered, for a different node.');
        return 1;
    }
    $token = bin2hex(random_bytes(32));
    if (! $nodes->where('hostname', $name)->update(['token_hash' => hash('sha256', $token)])) {
        $this->error('Register this hostname under Servers first.');
        return 1;
    }
    $this->line(json_encode(['directory' => $directory->local(), 'token' => $token], JSON_THROW_ON_ERROR));

    return 0;
})->purpose('Rotate a node’s read-only directory token and write its private configuration to stdout');

require_once __DIR__.'/../app/Console/FleetCommands.php';
