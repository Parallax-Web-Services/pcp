<?php

namespace App\Services;

use App\Models\Operator;
use App\Models\SiteArchive;
use App\Models\SiteLaunch;
use DomainException;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Str;

final class SiteLaunches
{
    public function __construct(
        private Hosting $host,
        private NativeHosting $native,
        private NodeDirectory $directory,
        private SiteDomains $names,
    ) {}

    public function key(): ?string
    {
        $file = config('pcp.launch_key_file');
        if (! $file || $this->native->enabled() || ! is_readable($file) || ! is_file($file)) {
            return null;
        }
        $key = trim((string) file_get_contents($file));

        return preg_match('/^[0-9a-f]{64}$/D', $key) ? $key : null;
    }

    public function available(): bool
    {
        return $this->key() !== null && $this->directory->local() !== null;
    }

    public function prepare(string $domain, string $webroot): array
    {
        if ($this->native->enabled() || $this->host->receipt($domain)) {
            throw new DomainException('Review the existing hosting record before preparing this site.');
        }
        $this->host->request('prepare', $domain, compact('webroot'));
        $state = $this->host->receipt($domain);
        if (($state['domain'] ?? null) !== $domain || ($state['webroot'] ?? null) !== $webroot) {
            throw new DomainException('The host did not confirm the private site. Review the host status before retrying.');
        }

        return $state;
    }

    private function snapshot(string $domain): array
    {
        $local = $this->directory->local();
        $nodes = $this->directory->nodes(true);
        $addresses = $nodes[$local] ?? [];
        if (! $local || ! $addresses) {
            throw new DomainException('Register this server and its public proxy addresses in Servers.');
        }
        foreach ($addresses as $address) {
            if (! filter_var($address, FILTER_VALIDATE_IP, FILTER_FLAG_GLOBAL_RANGE)) {
                throw new DomainException('The local server must have only public ingress addresses.');
            }
        }
        sort($addresses);
        $group = $this->names->group($domain);
        if ($group['primary'] !== $domain || count($group['domains']) > 10) {
            throw new DomainException('Use the original hosting name as primary with up to nine aliases for automatic HTTPS.');
        }
        $reserved = $this->names->reserved(array_diff($this->host->domains(), [$domain]), $local, $domain);
        if (SiteArchive::withTrashed()->whereIn('domain', $group['domains'])->exists()) {
            throw new DomainException('An archived site uses a requested name.');
        }
        foreach ($group['domains'] as $name) {
            if (! SiteDns::publicName($name) || strlen($name) > 241 || isset($nodes[$name]) || isset($reserved[$name])) {
                throw new DomainException("Choose an available public hostname. Check $name.");
            }
            $target = $this->directory->target($name);
            if ($target['node'] !== $local || ($name !== $domain && $target['title'])
                || ($target['redirect'] && ($name === $domain || $target['redirect'] !== "https://$domain/"))) {
                throw new DomainException("Check the expected server and redirect for $name in Settings.");
            }
        }
        $aliases = $group['aliases'];
        sort($aliases);

        return [$local, $addresses, $aliases];
    }

    private function receipt(string $domain): array
    {
        $state = $this->host->receipt($domain);
        if (($state['domain'] ?? null) !== $domain || ! empty($state['wordpressPrefix']) || ! empty($state['migration'])) {
            throw new DomainException('Automatic public hosting requires a prepared, private site without a migration.');
        }

        return $state;
    }

    public function start(string $domain, int $operator): void
    {
        if (! $this->available()) {
            throw new DomainException('The public HTTPS worker has not been paired with this server.');
        }
        DB::transaction(function () use ($domain, $operator) {
            $state = $this->receipt($domain);
            if (SiteLaunch::forSite($domain) || ! empty($state['publicHttps'])) {
                throw new DomainException('This site already has a public hosting configuration.');
            }
            $launch = new SiteLaunch;
            $launch->domain = $domain;
            [$launch->node, $launch->addresses, $launch->aliases] = $this->snapshot($domain);
            $launch->operator = $operator;
            $launch->token = bin2hex(random_bytes(24));
            $launch->release = $state['active'] ?? null;
            $launch->status = $launch->release ? 'queued' : 'waiting_release';
            $launch->next_at = now();
            $launch->save();
        });
    }

    public function change(string $domain, string $id, bool $cancel): void
    {
        DB::transaction(function () use ($domain, $id, $cancel) {
            $launch = SiteLaunch::where('domain', $domain)->findOrFail($id);
            if (! in_array($launch->status, ['waiting_release', 'queued', 'waiting_dns', 'failed'], true)) {
                throw new DomainException('Wait for this check to finish before changing the setup.');
            }
            if ($cancel) {
                $launch->delete();
                return;
            }
            $state = $this->receipt($domain);
            if (! empty($state['publicHttps'])) {
                throw new DomainException('Review the public hosting record before retrying.');
            }
            $launch->release = $state['active'] ?? null;
            $this->transition($launch, $launch->release ? 'queued' : 'waiting_release', null, 0);
        });
    }

    private function validate(SiteLaunch $job): ?string
    {
        if (! Operator::whereKey($job->operator)->where('is_active', true)->where('is_staff', true)->exists()) {
            throw new DomainException('The operator who authorized setup no longer has access.');
        }
        if ($this->snapshot($job->domain) !== [$job->node, $job->addresses, $job->aliases]) {
            throw new DomainException('Domains or server addresses changed. Cancel and start again.');
        }
        $active = $this->receipt($job->domain)['active'] ?? null;
        if ($job->release && $active !== $job->release) {
            throw new DomainException('The active release changed. Review it before retrying.');
        }

        return $active;
    }

    private function transition(SiteLaunch $job, string $status, ?string $message = null, ?int $after = null): void
    {
        $job->status = $status;
        $job->message = $message;
        $job->next_at = $after === null ? null : now()->addSeconds($after);
        if (in_array($status, ['queued', 'waiting_release', 'waiting_dns', 'failed'], true)) {
            $job->lease = null;
        }
        $job->save();
    }

    public function claim(): ?array
    {
        // Only a DNS lookup can be reclaimed without a worker journal.
        // Certificate issuance and promotion must resume with the same lease.
        $due = SiteLaunch::whereIn('status', ['queued', 'waiting_release', 'waiting_dns', 'checking'])
            ->where('next_at', '<=', now())->orderBy('next_at')->limit(10)->get();
        foreach ($due as $job) {
            $lock = GitHubDeployments::lock($job->domain);
            if (! $lock->get()) {
                continue;
            }
            try {
                $job = $job->fresh();
                if ($job && $job->next_at && ! $job->next_at->isFuture()) {
                    return $this->check($job);
                }
            } finally {
                $lock->release();
            }
        }

        return null;
    }

    private function check(SiteLaunch $job): array
    {
        try {
            $job->release = $this->validate($job);
        } catch (DomainException $error) {
            $this->transition($job, 'failed', $error->getMessage());
            return ['deferred' => true];
        }
        if (! $job->release) {
            $this->transition($job, 'waiting_release', null, 60);
            return ['deferred' => true];
        }
        $job->lease = (string) Str::uuid();
        $this->transition($job, 'checking', null, 300);

        return $job->only(['id', 'domain', 'aliases', 'addresses', 'token', 'lease', 'release']);
    }

    public function report(string $action, string $id, string $lease, ?string $message): string
    {
        if ($action === 'status') {
            return SiteLaunch::whereKey($id)->where('lease', $lease)->value('status') ?? 'expired';
        }
        $job = SiteLaunch::findOrFail($id);
        $lock = GitHubDeployments::lock($job->domain);
        if (! $lock->get()) {
            throw new DomainException('Site is busy. Retry the worker request.');
        }
        try {
            $job->refresh();
            if ($job->lease !== $lease) {
                throw new DomainException('Expired launch claim.');
            }
            $steps = ['issuing' => 'checking', 'stage' => 'issuing', 'finish' => 'staged'];
            if ($action === 'waiting_dns' && $job->status === 'checking') {
                $this->transition($job, 'waiting_dns', $message, 120);
            } elseif ($action === 'failed' && in_array($job->status, ['checking', 'issuing', 'staged'], true)) {
                if ($job->status !== 'checking') {
                    $this->route($job, 'revert');
                }
                $this->transition($job, 'failed', $message);
            } elseif (isset($steps[$action])) {
                $next = ['stage' => 'staged', 'finish' => 'live', 'issuing' => 'issuing'][$action];
                if ($job->status === $next) {
                    return $next;
                }
                if ($job->status !== $steps[$action]) {
                    throw new DomainException('Unexpected launch phase.');
                }
                $this->validate($job);
                $this->route($job, $action === 'issuing' ? 'preflight' : $action);
                DB::transaction(function () use ($job, $next) {
                    if ($next === 'live') {
                        foreach ($job->aliases as $alias) {
                            DB::table('site_destinations')->updateOrInsert(
                                ['domain' => $alias], ['redirect' => "https://{$job->domain}/"]
                            );
                        }
                    }
                    $this->transition($job, $next);
                });
            } else {
                throw new DomainException('Invalid launch update.');
            }

            return $job->status;
        } finally {
            $lock->release();
        }
    }

    private function route(SiteLaunch $job, string $phase): void
    {
        $this->host->request('launch-'.$phase, $job->domain, ['release' => $job->release, 'id' => $job->id]);
    }
}
