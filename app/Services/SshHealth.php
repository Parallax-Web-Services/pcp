<?php

namespace App\Services;

use DomainException;
use Symfony\Component\Process\Exception\ExceptionInterface as ProcessException;
use Symfony\Component\Process\Process;

final class SshHealth
{
    private const FAILED = 'Server health unavailable.';

    // Fixed Linux probe. Strip process counts and device names before sending the result.
    private const PROBE = <<<'SH'
        export LC_ALL=C
        awk 'FILENAME == "/proc/uptime" { print $1 }
             FILENAME == "/proc/loadavg" { print $1, $2, $3 }
             $1 == "MemAvailable:" && $3 == "kB" { available = $2 }
             END { print (available == "" ? "-" : available) }' /proc/uptime /proc/loadavg /proc/meminfo &&
        df -Pk / | awk 'NF >= 6 && $NF == "/" { print $(NF-4), $(NF-3), $(NF-2), $(NF-1) }'
        SH;

    public static function validAlias(string $alias): bool
    {
        return (bool) preg_match('/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,252}$/D', $alias);
    }

    public function inspect(string $alias): array
    {
        if (! self::validAlias($alias)) {
            throw new DomainException(self::FAILED);
        }

        $output = '';
        $remaining = 4096;
        try {
            $ssh = new Process([
                'ssh', '-n', '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                '-o', 'UpdateHostKeys=no', '-o', 'VerifyHostKeyDNS=no', '-o', 'CheckHostIP=no',
                '-o', 'ForwardAgent=no', '-o', 'ForwardX11=no', '-o', 'ClearAllForwardings=yes',
                '-o', 'Tunnel=no', '-o', 'PermitLocalCommand=no', '-o', 'ControlPath=none',
                '-o', 'AddKeysToAgent=no', '-o', 'ConnectTimeout=4', '-o', 'ConnectionAttempts=1',
                '--', $alias, self::PROBE,
            ], timeout: 8);
            // Read both pipes within one budget, without Symfony retaining a second copy.
            $code = $ssh->disableOutput()->run(static function ($stream, $chunk) use (&$output, &$remaining) {
                if ($remaining < 0) {
                    return;
                }
                $remaining -= strlen($chunk);
                if ($remaining < 0) {
                    throw new DomainException(self::FAILED);
                }
                if ($stream === Process::OUT) {
                    $output .= $chunk;
                }
            });
        } catch (ProcessException) {
            throw new DomainException(self::FAILED);
        }
        if ($code !== 0) {
            throw new DomainException(self::FAILED);
        }

        // KiB counts are capped at 15 digits so byte conversions fit a signed 64-bit integer.
        $format = <<<'REGEX'
            ~\A
            ([0-9]{1,10})(?:\.[0-9]{1,3})?\n
            ([0-9]{1,7}(?:\.[0-9]{1,3})?)\x20([0-9]{1,7}(?:\.[0-9]{1,3})?)\x20([0-9]{1,7}(?:\.[0-9]{1,3})?)\n
            (-|[0-9]{1,15})\n
            ([0-9]{1,15})\x20([0-9]{1,15})\x20([0-9]{1,15})\x20([0-9]{1,3})%\n?
            \z~x
            REGEX;
        if (! preg_match($format, $output, $values)) {
            throw new DomainException(self::FAILED);
        }
        [, $uptime, $one, $five, $fifteen, $memory, $total, $used, $available, $percent] = $values;
        if ($total < 1 || $used + $available > $total || $percent > 100) {
            throw new DomainException(self::FAILED);
        }

        return [
            'uptimeSeconds' => (int) $uptime,
            'loadAverage' => ['oneMinute' => (float) $one, 'fiveMinutes' => (float) $five, 'fifteenMinutes' => (float) $fifteen],
            'rootFilesystem' => [
                'totalBytes' => $total * 1024, 'usedBytes' => $used * 1024,
                'availableBytes' => $available * 1024, 'usedPercent' => (int) $percent,
            ],
            'availableMemoryBytes' => $memory === '-' ? null : $memory * 1024,
        ];
    }
}
