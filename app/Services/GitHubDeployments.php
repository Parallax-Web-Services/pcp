<?php

namespace App\Services;

use App\Models\SiteArchive;
use DomainException;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Str;

final class GitHubDeployments
{
    public function __construct(private Hosting $host, private NativeHosting $native) {}

    // Serialize deployment settings, archive and polling without holding SQLite
    // write transactions across network calls. The host also checks the live SHA.
    public static function lock(string $domain)
    {
        return Cache::lock('pcp-deployment:'.$domain, 240);
    }

    public function connection(string $domain): ?object
    {
        return DB::table('github_deployments')->where('domain', $domain)->first();
    }

    public function connect(string $domain, string $repository, string $branch): void
    {
        if ($this->connection($domain)) {
            throw new DomainException('Disconnect the existing repository before connecting another.');
        }
        $head = $this->head($domain, $repository, $branch);
        DB::table('github_deployments')->insert(compact('domain', 'repository', 'branch', 'head') + [
            'id' => (string) Str::uuid(), 'checked_at' => now(),
        ]);
    }

    private function head(string $domain, string $repository, string $branch): string
    {
        $reply = $this->host->request('github-head', $domain, compact('repository', 'branch'));
        if (! is_string($reply['head'] ?? null) || ! preg_match('/^[0-9a-f]{40}$/D', $reply['head'])) {
            throw new DomainException('The host could not verify this GitHub branch.');
        }

        return $reply['head'];
    }

    public function refresh(object $link): string
    {
        try {
            $head = $this->head($link->domain, $link->repository, $link->branch);
        } catch (DomainException $error) {
            $this->update($link, ['last_error' => $error->getMessage()]);
            throw $error;
        }
        $this->update($link, ['head' => $head, 'checked_at' => now(), 'last_error' => null]);

        return $head;
    }

    private function update(object $link, array $changes): void
    {
        DB::table('github_deployments')->where('id', $link->id)->update($changes);
    }

    private function healthy(object $link, array $state): bool
    {
        $check = $state['deployment']['last_check'] ?? null;

        return $link->last_deployed !== null && $link->last_deployed === ($state['active'] ?? null)
            && ! empty($state['deployment']['path']) && ($check['ok'] ?? false) === true
            && ($check['release'] ?? null) === $link->last_deployed;
    }

    public function automatic(object $link, array $state, bool $enable): void
    {
        if ($enable && (! $this->healthy($link, $state) || $link->last_deployed !== $link->head)) {
            throw new DomainException('Deploy the latest GitHub commit and verify its health before enabling automatic deployments.');
        }
        $this->update($link, ['automatic' => $enable, 'last_error' => null]);
    }

    public function disconnect(object $link): void
    {
        DB::table('github_deployments')->where('id', $link->id)->delete();
    }

    public function deploy(object $link, string $release, string $previous, ?string $healthPath = null): void
    {
        // Reserve the commit before dispatch. A lost reply or rollback must never
        // cause a timer to keep replaying the same deployment.
        $this->update($link, ['attempted' => $release, 'automatic' => false,
            'last_error' => 'Deployment not yet confirmed. Check the current release before retrying.']);
        try {
            $this->host->request('github-deploy', $link->domain, [
                'repository' => $link->repository, 'branch' => $link->branch,
                'release' => $release, 'previous' => $previous, 'health_path' => $healthPath,
            ]);
        } catch (DomainException $error) {
            $this->update($link, ['last_error' => $error->getMessage()]);
            throw $error;
        }
        $this->update($link, ['last_deployed' => $release, 'last_error' => null, 'automatic' => (bool) $link->automatic]);
    }

    public function poll(string $domain): void
    {
        if ($this->native->enabled()) {
            return;
        }
        $lock = self::lock($domain);
        if (! $lock->get()) {
            return;
        }
        try {
            $link = $this->connection($domain);
            if (! $link?->automatic || SiteArchive::withTrashed()->where('domain', $domain)->exists()) {
                return;
            }
            $state = $this->host->receipt($domain);
            if (! $state || ! $this->healthy($link, $state)) {
                $this->update($link, ['automatic' => false,
                    'last_error' => 'Automatic deployments paused. Review the active release and its health check.']);
                return;
            }
            $head = $this->refresh($link);
            if ($head !== $link->last_deployed && $head !== $link->attempted) {
                $this->deploy($link, $head, $state['active'], $state['deployment']['path']);
            }
        } finally {
            $lock->release();
        }
    }
}
