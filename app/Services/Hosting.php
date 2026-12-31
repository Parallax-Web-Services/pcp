<?php

namespace App\Services;

use App\Models\Site;
use DomainException;

class Hosting
{
    public function known(string $domain, int $operator, NativeHosting $native): bool
    {
        return Site::whereKey($domain)->exists() || ($native->enabled()
            ? in_array($domain, $native->domains($operator), true)
            : $this->receipt($domain) !== null);
    }

    public function domains(): array
    {
        return array_map(fn ($path) => basename($path, '.json'), glob(config('pcp.receipts').'/*.json') ?: []);
    }

    public function domain(string $value): string
    {
        $name = strtolower(rtrim(trim($value), '.'));
        abort_unless(strlen($name) <= 253 && filter_var($name, FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME)
            && ! filter_var($name, FILTER_VALIDATE_IP), 404);

        return $name;
    }

    public function receipt(string $domain): ?array
    {
        $path = config('pcp.receipts').'/'.$this->domain($domain).'.json';

        return is_file($path) ? json_decode(file_get_contents($path), true, flags: JSON_THROW_ON_ERROR) : null;
    }

    public function request(string $action, string $domain, array $arguments): array
    {
        return $this->send(config('pcp.socket'), $action, $domain, $arguments);
    }

    public function send(string $path, string $action, string $domain, array $arguments): array
    {
        $socket = @stream_socket_client('unix://'.$path, $error, $reason, 5);
        if (! $socket) {
            throw new DomainException('The host service is unavailable. Refresh the site before retrying.');
        }
        try {
            stream_set_timeout($socket, 90);
            $packet = json_encode(['action' => $action, 'domain' => $domain] + $arguments,
                JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES)."\n";
            $files = $action === 'files';
            if (strlen($packet) > ($files ? 6 * 1024 * 1024 : 4096)) {
                throw new DomainException('The host could not accept these settings.');
            }
            $offset = 0;
            while ($offset < strlen($packet)) {
                $written = @fwrite($socket, substr($packet, $offset, 65536));
                if (! $written) {
                    throw new DomainException('The host did not accept the request.');
                }
                $offset += $written;
            }
            $reply = json_decode(fgets($socket, $files ? 12 * 1024 * 1024 : 8193) ?: '', true);
        } finally {
            fclose($socket);
        }
        if ($action === 'launch-finish' && ! is_bool($reply['ok'] ?? null)) {
            // A dropped reply can follow a successful commit. Signal the proxy to reconcile.
            abort(503, 'The host has not confirmed the launch.');
        }
        if (($reply['ok'] ?? false) !== true) {
            throw new DomainException($reply['error'] ?? 'The host did not confirm this operation. Refresh the site before retrying.');
        }

        return $reply;
    }
}
