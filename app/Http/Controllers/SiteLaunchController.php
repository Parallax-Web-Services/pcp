<?php

namespace App\Http\Controllers;

use App\Services\GitHubDeployments;
use App\Services\Hosting;
use App\Services\SiteLaunches;
use DomainException;
use Illuminate\Database\Eloquent\ModelNotFoundException;
use Illuminate\Http\Request;

final class SiteLaunchController
{
    public function update(Request $request, string $domain, Hosting $host, SiteLaunches $launches)
    {
        $domain = $host->domain($domain);
        $data = $request->validate([
            'operation' => 'required|in:start,retry,cancel',
            'id' => 'required_unless:operation,start|uuid',
            'confirmation' => 'required_if:operation,start|string',
            'release' => 'nullable|string|max:64',
        ]);
        $lock = GitHubDeployments::lock($domain);
        if (! $lock->get()) {
            return back()->withErrors(['setup' => 'Wait for the current deployment to finish.']);
        }
        try {
            $cancel = $data['operation'] === 'cancel';
            if (! $cancel && ($host->receipt($domain)['active'] ?? null) !== ($data['release'] ?? null)) {
                throw new DomainException('The active release changed. Refresh and review it before starting.');
            }
            if ($data['operation'] === 'start') {
                if ($data['confirmation'] !== $domain) {
                    throw new DomainException("Enter $domain to approve public hosting.");
                }
                $launches->start($domain, $request->user()->id);
            } else {
                $launches->change($domain, $data['id'], $cancel);
            }
        } catch (DomainException $error) {
            return back()->withErrors(['setup' => $error->getMessage()]);
        } finally {
            $lock->release();
        }

        return to_route('sites.show', $domain)->with('status', $cancel
            ? 'Automatic HTTPS setup canceled. Private hosting is unchanged.'
            : 'Automatic HTTPS setup requested. Check the DNS records below.');
    }

    public function worker(Request $request, SiteLaunches $launches)
    {
        $key = $launches->key();
        $gateway = config('pcp.gateway');
        $local = ! $gateway && $request->getHost() === '127.0.0.1' && $request->ip() === '127.0.0.1';
        $paired = $request->isSecure() && $request->ip() === $gateway && $request->getHost() === config('pcp.hostname');
        abort_unless($key && ($paired || $local)
            && hash_equals($key, (string) $request->bearerToken()), 404);
        abort_unless($request->isJson(), 415);
        $data = $request->validate([
            'action' => 'required|in:claim,status,waiting_dns,issuing,stage,finish,failed',
            'id' => 'required_unless:action,claim|uuid',
            'lease' => 'required_unless:action,claim|uuid',
            'message' => 'nullable|string|max:512',
        ]);
        try {
            $result = $data['action'] === 'claim'
                ? ['job' => $launches->claim()]
                : ['status' => $launches->report($data['action'], $data['id'], $data['lease'], $data['message'] ?? null)];
        } catch (DomainException|ModelNotFoundException) {
            return response()->json(['error' => 'Launch update rejected.'], 409);
        }

        return response()->json($result)->header('Cache-Control', 'no-store');
    }
}
