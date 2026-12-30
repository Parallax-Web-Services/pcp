<?php

use App\Services\SshHealth;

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
    case "$3" in *'/proc/uptime'*'/proc/loadavg'*'/proc/meminfo'*'df -Pk /'*) ;; *) exit 1 ;; esac
    memory=120
    disk="1000 510 450 54%"
    case "$2" in
        unavailable) printf 'sensitive-user@host\n' >&2; exit 255 ;;
        banner) printf 'sensitive-user@host\n' ;;
        old-linux) memory='-' ;;
        overflow) memory=9999999999999999999 ;;
        negative) memory=-1 ;;
        excessive) printf '%05000d' 0 >&2 ;;
        verbose) printf '%05000d' 0 ;;
        invalid) disk='1000 510 500 50%' ;;
        percent) disk='1000 510 450 150%' ;;
        slow) exec /bin/sleep 30 ;;
    esac
    printf '735.52\n0.05 1.50 2.08\n%s\n%s\n' "$memory" "$disk"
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
];
if ($health->inspect('demo-node_1.linux') !== $expected) {
    throw new RuntimeException('Unexpected Linux metric conversion.');
}
$expected['availableMemoryBytes'] = null;
if ($health->inspect('old-linux') !== $expected) {
    throw new RuntimeException('Missing MemAvailable should return null.');
}
foreach (['', 'user@host', '-Fconfig', 'host:22', "host\n", '/path', 'host; command', str_repeat('a', 254),
    'banner', 'unavailable', 'overflow', 'negative', 'verbose', 'excessive', 'percent', 'invalid', 'slow'] as $name) {
    try {
        $health->inspect($name);
        throw new RuntimeException("Unexpected success for $name.");
    } catch (DomainException $error) {
        if ($error->getMessage() !== 'Server health unavailable.' || $error->getPrevious()) {
            throw new RuntimeException('Error details were not sanitized.');
        }
    }
}
echo "SSH health fixture passed.\n";
