<?php

namespace App\Services;

/** Shared by the local connection test and the stdio tools. */
final readonly class SshWorker
{
    public function __construct(public SshProfile $profile, private SshHealth $health = new SshHealth) {}

    /** @return array<string, list<string>> The only arguments advertised to an MCP client. */
    public function tools(): array
    {
        $tools = ['pcp_ssh_health' => []];
        if ($this->profile->services) {
            $tools['pcp_ssh_service'] = $this->profile->services;
        }
        if ($this->profile->applications) {
            $tools['pcp_ssh_application'] = array_keys($this->profile->applications);
        }

        return $tools;
    }

    public function call(string $tool, array $arguments): array
    {
        $profile = $this->profile;
        $allowed = $this->tools()[$tool] ?? null;
        $selected = $arguments['name'] ?? null;
        $valid = $allowed === [] ? $arguments === []
            : $allowed !== null && array_keys($arguments) === ['name'] && in_array($selected, $allowed, true);
        if (! $valid) {
            $profile->audit($allowed === null ? 'unknown' : $tool, 'arguments');
            throw new SshFailure('arguments');
        }

        $id = bin2hex(random_bytes(8));
        $profile->audit($tool, 'started', $selected, $id);
        try {
            // Running stdio processes lose access when an entry is removed, replaced or edited.
            if ($profile->revision !== null && (array) SshProfile::load($profile->label) !== (array) $profile) {
                throw new SshFailure('profile');
            }
            $data = match ($tool) {
                'pcp_ssh_health' => $this->health->inspect($profile->alias),
                'pcp_ssh_service' => $this->health->service($profile->alias, $selected),
                'pcp_ssh_application' => ['application' => $selected]
                    + $this->health->application($profile->alias, $profile->applications[$selected]),
            };
        } catch (SshFailure $failure) {
            $profile->audit($tool, $failure->reason, $selected, $id);
            throw $failure;
        }

        $profile->audit($tool, 'ok', $selected, $id);

        return ['target' => $profile->label, 'checkedAt' => gmdate('Y-m-d\TH:i:s\Z')] + $data;
    }
}
