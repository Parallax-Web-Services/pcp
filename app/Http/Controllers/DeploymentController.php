<?php

namespace App\Http\Controllers;

use App\Models\SiteArchive;
use App\Services\GitHubDeployments;
use App\Services\Hosting;
use App\Services\NativeHosting;
use DomainException;
use Illuminate\Http\Request;

class DeploymentController
{
    public function __construct(private Hosting $host, private GitHubDeployments $github) {}

    public function update(Request $request, NativeHosting $native, string $domain)
    {
        abort_if($native->enabled(), 404);
        $domain = $this->host->domain($domain);
        $target = [$domain, 'tab' => 'deployments'];
        $lock = GitHubDeployments::lock($domain);
        if (! $lock->get()) {
            return to_route('sites.show', $target)->withErrors(['deployment' => 'A deployment is already in progress. Refresh before retrying.']);
        }
        try {
            abort_if(SiteArchive::withTrashed()->where('domain', $domain)->exists(), 404);
            $state = $this->host->receipt($domain);
            abort_unless($state && ($state['domain'] ?? null) === $domain, 404);
            $message = $this->perform($request, $domain, $state);

            return to_route('sites.show', $target)->with('status', $message);
        } catch (DomainException $error) {
            return to_route('sites.show', $target)->withErrors(['deployment' => $error->getMessage()]);
        } finally {
            $lock->release();
        }
    }

    private function perform(Request $request, string $domain, array $state): string
    {
        $operation = $request->input('operation');
        $link = $this->github->connection($domain);
        if ($operation === 'health') {
            $request->validate(['path' => 'present|nullable|string|max:256']);
            $path = $request->input('path') ?? '';
            $this->host->request('health-path', $domain, compact('path'));
            if ($path === '' && $link?->automatic) {
                $this->github->automatic($link, $state, false);
            }

            return $path === '' ? 'Health checks and automatic deployments disabled.' : 'Release health check saved.';
        }
        if ($operation === 'check') {
            $this->host->request('check-health', $domain, []);

            return 'The current release passed its health check.';
        }
        if ($operation === 'connect') {
            $fields = $request->validate([
                'repository' => ['required', 'string', 'max:140', 'regex:~^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}$~D'],
                'branch' => ['required', 'string', 'max:200', 'regex:~^[A-Za-z0-9_][A-Za-z0-9._/-]*$~D'],
            ]);
            $this->github->connect($domain, $fields['repository'], $fields['branch']);

            return 'Repository connected. Review the commit before deploying.';
        }
        if (! $link || $link->id !== $request->input('connection')) {
            throw new DomainException('This repository connection has changed. Refresh the page.');
        }
        if ($operation === 'disconnect') {
            $this->github->disconnect($link);

            return 'GitHub disconnected. The current release is unchanged.';
        }
        if ($operation === 'automatic') {
            $request->validate(['enabled' => 'required|boolean']);
            $enabled = $request->boolean('enabled');
            $this->github->automatic($link, $state, $enabled);

            return $enabled ? 'Automatic deployments enabled.' : 'Automatic deployments disabled.';
        }
        if ($operation === 'refresh') {
            $this->github->refresh($link);

            return 'Checked the latest GitHub commit.';
        }
        if ($operation === 'deploy') {
            $previous = $state['active'] ?? 'empty';
            if ($link->head !== $request->input('release') || $request->input('previous') !== $previous) {
                throw new DomainException('The commit or current release has changed. Review the new release before deploying.');
            }
            $this->github->deploy($link, $link->head, $previous);

            return 'Deployed GitHub commit '.substr($link->head, 0, 12).'.';
        }
        abort(400);
    }
}
