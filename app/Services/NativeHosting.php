<?php

namespace App\Services;

use DomainException;

final class NativeHosting
{
    public function enabled(): bool
    {
        return (bool) config('pcp.native_socket');
    }

    public function domains(int $operator): array
    {
        return $this->send($operator, ['action' => 'inventory'])['hosts'];
    }

    public function inspect(int $operator, string $hostname): array
    {
        return $this->send($operator, ['action' => 'inspect', 'hostname' => $hostname])['route'];
    }

    public function activate(int $operator, string $hostname, string $key): void
    {
        $this->send($operator, ['action' => 'activate', 'hostname' => $hostname, 'key' => $key]);
    }

    private function send(int $operator, array $request): array
    {
        $socket = @stream_socket_client('unix://'.config('pcp.native_socket'), timeout: 2);
        if ($socket === false) {
            throw new DomainException('The native host service is unavailable.');
        }
        try {
            stream_set_timeout($socket, 25);
            $packet = json_encode($request + ['operator' => $operator], JSON_THROW_ON_ERROR)."\n";
            if (@fwrite($socket, $packet) !== strlen($packet)) {
                throw new DomainException('The host service could not receive the full request.');
            }
            $response = @fgets($socket, 16385);
            $reply = $response && str_ends_with($response, "\n") ? json_decode($response, true) : null;
        } finally {
            fclose($socket);
        }
        if (($reply['ok'] ?? false) !== true) {
            throw new DomainException($reply['error'] ?? 'The host did not confirm the request. Retry the same operation.');
        }

        return $reply;
    }
}
