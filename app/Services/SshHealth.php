<?php

namespace App\Services;

use Symfony\Component\Process\Exception\ExceptionInterface as ProcessException;
use Symfony\Component\Process\Exception\ProcessTimedOutException;
use Symfony\Component\Process\Process;

final class SshHealth
{
    private const PROBE = <<<'SH'
        export LC_ALL=C
        awk 'FILENAME == "/proc/uptime" { print $1 }
             FILENAME == "/proc/loadavg" { print $1, $2, $3 }
             FILENAME == "/proc/stat" && /^cpu[0-9]+ / { cpu++ }
             $1 == "MemAvailable:" && $3 == "kB" { available = $2 }
             $1 == "MemTotal:" && $3 == "kB" { total = $2 }
             END { print (available == "" ? "-" : available), total, cpu }' /proc/uptime /proc/loadavg /proc/meminfo /proc/stat &&
        df -Pk / | awk 'NF >= 6 && $NF == "/" { print $(NF-4), $(NF-3), $(NF-2), $(NF-1) }'
        SH;

    public static function validAlias(string $alias): bool
    {
        return (bool) preg_match('/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,252}$/D', $alias);
    }

    public static function validUnit(string $unit): bool
    {
        return (bool) preg_match('/^[a-zA-Z0-9][a-zA-Z0-9_.@-]{0,95}\.service$/D', $unit);
    }

    public static function validEndpoint(string $endpoint): bool
    {
        return strlen($endpoint) <= 160
            && preg_match('~^([1-9][0-9]{0,4})/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]*$~D', $endpoint, $matches)
            && (int) $matches[1] <= 65535;
    }

    public function inspect(string $alias): array
    {
        $output = $this->run($alias, self::PROBE, 'health');

        // KiB counts are capped at 15 digits so byte conversions fit a signed 64-bit integer.
        $format = <<<'REGEX'
            ~\A
            ([0-9]{1,10})(?:\.[0-9]{1,3})?\n
            ([0-9]{1,7}(?:\.[0-9]{1,3})?)\x20([0-9]{1,7}(?:\.[0-9]{1,3})?)\x20([0-9]{1,7}(?:\.[0-9]{1,3})?)\n
            (-|[0-9]{1,15})\x20([0-9]{1,15})\x20([1-9][0-9]{0,5})\n
            ([0-9]{1,15})\x20([0-9]{1,15})\x20([0-9]{1,15})\x20([0-9]{1,3})%\n?
            \z~x
            REGEX;
        if (! preg_match($format, $output, $values)) {
            throw new SshFailure('format');
        }
        [, $uptime, $one, $five, $fifteen, $memory, $ram, $cpu, $total, $used, $available, $percent] = $values;
        if ($total < 1 || $used + $available > $total || $percent > 100 || $ram < 1 || ($memory !== '-' && $memory > $ram)) {
            throw new SshFailure('format');
        }

        return [
            'uptimeSeconds' => (int) $uptime,
            'loadAverage' => ['oneMinute' => (float) $one, 'fiveMinutes' => (float) $five, 'fifteenMinutes' => (float) $fifteen],
            'rootFilesystem' => [
                'totalBytes' => $total * 1024, 'usedBytes' => $used * 1024,
                'availableBytes' => $available * 1024, 'usedPercent' => (int) $percent,
            ],
            'availableMemoryBytes' => $memory === '-' ? null : $memory * 1024,
            'totalMemoryBytes' => $ram * 1024,
            'logicalCpuCount' => (int) $cpu,
        ];
    }

    public function service(string $alias, string $unit): array
    {
        if (! self::validUnit($unit)) {
            throw new SshFailure('arguments');
        }

        $command = "LC_ALL=C systemctl --no-pager --no-ask-password show --property=LoadState --property=ActiveState -- '$unit'";
        $lines = explode("\n", rtrim($this->run($alias, $command, 'systemd'), "\n"));
        sort($lines);
        if (count($lines) !== 2
            || ! preg_match('/^ActiveState=(active|reloading|inactive|failed|activating|deactivating|maintenance|refreshing)$/D', $lines[0], $state)
            || ! preg_match('/^LoadState=(loaded|not-found|masked|bad-setting|error|stub|merged)$/D', $lines[1], $load)) {
            throw new SshFailure('format');
        }

        return ['service' => $unit, 'loadState' => $load[1], 'activeState' => $state[1]];
    }

    public function application(string $alias, string $endpoint): array
    {
        if (! self::validEndpoint($endpoint)) {
            throw new SshFailure('arguments');
        }

        // Disable curlrc, proxies and redirects. Never return the body, URL or headers.
        $command = "LC_ALL=C curl --disable --noproxy '*' --proto '=http' --silent --output /dev/null "
            ."--max-time 3 --connect-timeout 2 --max-filesize 1048576 --write-out '%{http_code} %{time_total}' "
            ."-- 'http://127.0.0.1:$endpoint'";
        $output = $this->run($alias, $command, 'app_connect');
        if (! preg_match('/^([1-5][0-9]{2}) ([0-9]\.[0-9]{1,6})$/D', $output, $match)) {
            throw new SshFailure('format');
        }

        return ['httpStatus' => (int) $match[1], 'durationMs' => (int) round((float) $match[2] * 1000)];
    }

    private function run(string $alias, string $probe, string $failure): string
    {
        if (! self::validAlias($alias)) {
            throw new SshFailure('arguments');
        }
        $output = $errors = '';
        $remaining = 4096;
        try {
            $ssh = new Process([
                'ssh', '-n', '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                '-o', 'UpdateHostKeys=no', '-o', 'VerifyHostKeyDNS=no', '-o', 'CheckHostIP=no',
                '-o', 'ForwardAgent=no', '-o', 'ForwardX11=no', '-o', 'ClearAllForwardings=yes',
                '-o', 'Tunnel=no', '-o', 'PermitLocalCommand=no', '-o', 'ControlPath=none',
                '-o', 'AddKeysToAgent=no', '-o', 'ConnectTimeout=4', '-o', 'ConnectionAttempts=1',
                '--', $alias, $probe,
            ], env: ['LC_ALL' => 'C'], timeout: 8);
            // Read both pipes within one budget, without Symfony retaining a second copy.
            $code = $ssh->disableOutput()->run(static function ($stream, $chunk) use (&$output, &$errors, &$remaining) {
                if ($remaining < 0) {
                    return;
                }
                $remaining -= strlen($chunk);
                if ($remaining < 0) {
                    throw new SshFailure('output_limit');
                }
                if ($stream === Process::OUT) {
                    $output .= $chunk;
                } else {
                    $errors .= $chunk;
                }
            });
        } catch (ProcessTimedOutException) {
            throw new SshFailure('timeout');
        } catch (ProcessException) {
            throw new SshFailure('client');
        }

        if ($code === 255) {
            throw new SshFailure(match (true) {
                str_contains($errors, 'Host key verification failed') => 'host_key',
                str_contains($errors, 'Permission denied') => 'auth',
                str_contains($errors, 'timed out') => 'timeout',
                default => 'connect',
            });
        }
        if ($code !== 0) {
            throw new SshFailure(match (true) {
                $code === 127 && str_contains($errors, 'proc_open') => 'client',
                $code === 127 => 'dependency',
                $failure === 'app_connect' && $code === 28 => 'app_timeout',
                $failure === 'app_connect' && $code === 63 => 'app_size',
                default => $failure,
            });
        }

        return $output;
    }
}
