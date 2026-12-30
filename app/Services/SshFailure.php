<?php

namespace App\Services;

use DomainException;

/** Only these messages can cross the SSH boundary. Never include output or an exception chain. */
final class SshFailure extends DomainException
{
    public function __construct(public readonly string $reason)
    {
        parent::__construct(match ($reason) {
            'arguments' => 'Use only the advertised arguments and allowed names.',
            'profile' => 'Connection removed or changed. Check the worker profile and regenerate the client entry.',
            'audit' => 'Worker audit unavailable. Check the worker directory permissions and free space.',
            'timeout' => 'SSH timed out. Check network reachability and the target load.',
            'host_key' => 'Host key verification failed. Verify the fingerprint independently before updating known hosts.',
            'auth' => 'SSH authentication failed. Check the worker account and its identity or agent.',
            'connect' => 'SSH connection failed. Check the SSH alias, network and verified host key.',
            'client' => 'Cannot start OpenSSH. Check that ssh is installed on the worker.',
            'dependency' => 'Probe unavailable. Check that the required utilities are installed on the target.',
            'systemd' => 'Service inspection failed. Check systemd and read permissions.',
            'app_connect' => 'Local HTTP check failed. Check the configured port and application listener.',
            'app_timeout' => 'Local HTTP check timed out after three seconds.',
            'app_size' => 'Health response exceeded the one MiB limit. Use a small health endpoint.',
            'output_limit' => 'Probe output exceeded the limit. Check for login banners or SSH warnings.',
            'format' => 'Unexpected probe response. Check target compatibility and noninteractive login banners.',
            default => 'Health probe failed. Check access to Linux /proc, awk and df on the target.',
        });
    }
}
