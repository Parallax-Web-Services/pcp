<?php

use App\Models\Operator;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Hash;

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
