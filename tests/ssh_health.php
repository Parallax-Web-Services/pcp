<?php

use App\Services\SshHealth;
use App\Services\SshFailure;

require __DIR__.'/../vendor/autoload.php';

// Never try a real SSH binary. The fixture is the only program on the subprocess PATH.
$dir = sys_get_temp_dir().'/pcp-health-'.bin2hex(random_bytes(8));
mkdir($dir, 0700);
$script = $dir.'/ssh';
register_shutdown_function(static function () use ($script, $dir) {
    unlink($script);
    rmdir($dir);
});
file_put_contents($script, <<<'SH'
    #!/bin/sh
    set -eu
    for option in '-T' '-n' BatchMode=yes StrictHostKeyChecking=yes UpdateHostKeys=no ForwardAgent=no ForwardX11=no ClearAllForwardings=yes ControlPath=none ConnectTimeout=4; do
        case " $* " in *" $option "*) ;; *) exit 1 ;; esac
    done
    while [ "$1" != -- ]; do shift; done
    [ "$#" -eq 3 ]
    case "$3" in *sudo*|*hostname*|*whoami*) exit 1 ;; esac
    case "$3" in
        *systemctl*"-- 'web.service'")
            printf 'LoadState=loaded\nActiveState=active\n'
            exit 0 ;;
        *"curl --disable --noproxy '*'"*"-- 'http://127.0.0.1:8000/up'")
            case "$2" in
                timeout) exit 28 ;;
                large) exit 63 ;;
                refused) exit 7 ;;
                payload) printf 'sensitive-user@host' ;;
                *) printf '302 0.123456' ;;
            esac
            exit 0 ;;
        *'/proc/uptime'*'/proc/loadavg'*'/proc/meminfo'*'/proc/stat'*'df -Pk /'*) ;;
        *) exit 1 ;;
    esac
    memory=120
    disk="1000 510 450 54%"
    case "$2" in
        unavailable) printf 'sensitive-user@host\n' >&2; exit 255 ;;
        identity) printf 'sensitive-user@host: Permission denied\n' >&2; exit 255 ;;
        trust) printf 'sensitive-user@host Host key verification failed\n' >&2; exit 255 ;;
        missing) exit 127 ;;
        banner) printf 'sensitive-user@host\n' ;;
        old-linux) memory='-' ;;
        overflow) memory=9999999999999999999 ;;
        negative) memory=-1 ;;
        inconsistent) memory=2024 ;;
        excessive) printf '%05000d' 0 >&2 ;;
        verbose) printf '%05000d' 0 ;;
        invalid) disk='1000 510 500 50%' ;;
        percent) disk='1000 510 450 150%' ;;
        slow) exec /bin/sleep 30 ;;
    esac
    printf '735.52\n0.05 1.50 2.08\n%s 1024 4\n%s\n' "$memory" "$disk"
    SH);
chmod($script, 0700);
putenv("PATH=$dir");
$_ENV['PATH'] = $_SERVER['PATH'] = $dir;
$health = new SshHealth;
$expected = [
    'uptimeSeconds' => 735,
    'loadAverage' => ['oneMinute' => 0.05, 'fiveMinutes' => 1.5, 'fifteenMinutes' => 2.08],
    'rootFilesystem' => [
        'totalBytes' => 1024000, 'usedBytes' => 522240, 'availableBytes' => 460800, 'usedPercent' => 54,
    ],
    'availableMemoryBytes' => 122880,
    'totalMemoryBytes' => 1048576,
    'logicalCpuCount' => 4,
];
if ($health->inspect('demo-node_1.linux') !== $expected) {
    throw new RuntimeException('Unexpected Linux metric conversion.');
}
$expected['availableMemoryBytes'] = null;
if ($health->inspect('old-linux') !== $expected) {
    throw new RuntimeException('Missing MemAvailable should return null.');
}
if ($health->service('demo', 'web.service') !== ['service' => 'web.service', 'loadState' => 'loaded', 'activeState' => 'active']
    || $health->application('demo', '8000/up') !== ['httpStatus' => 302, 'durationMs' => 123]) {
    throw new RuntimeException('Unexpected service or HTTP diagnostics.');
}
foreach (['timeout' => 'app_timeout', 'large' => 'app_size', 'refused' => 'app_connect', 'payload' => 'format'] as $name => $reason) {
    try {
        $health->application($name, '8000/up');
        throw new RuntimeException("Unexpected success for $name.");
    } catch (SshFailure $error) {
        if ($error->reason !== $reason || str_contains($error->getMessage(), 'sensitive-user')) {
            throw new RuntimeException('Unexpected HTTP error.');
        }
    }
}
$invalid = ['', 'user@host', '-Fconfig', 'host:22', "host\n", '/path', 'host; command', str_repeat('a', 254)];
$cases = array_fill_keys($invalid, 'arguments') + [
    'banner' => 'format', 'unavailable' => 'connect', 'identity' => 'auth', 'trust' => 'host_key', 'missing' => 'dependency',
    'overflow' => 'format', 'negative' => 'format', 'inconsistent' => 'format', 'verbose' => 'output_limit',
    'excessive' => 'output_limit', 'percent' => 'format', 'invalid' => 'format', 'slow' => 'timeout',
];
foreach ($cases as $name => $reason) {
    try {
        $health->inspect($name);
        throw new RuntimeException("Unexpected success for $name.");
    } catch (SshFailure $error) {
        if ($error->reason !== $reason || str_contains($error->getMessage(), 'sensitive-user') || $error->getPrevious()) {
            throw new RuntimeException("Unexpected SSH error for $name.");
        }
    }
}
echo "SSH health fixture passed.\n";
