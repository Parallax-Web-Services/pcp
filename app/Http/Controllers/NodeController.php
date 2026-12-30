<?php

namespace App\Http\Controllers;

use App\Services\NodeDirectory;
use App\Services\SiteDns;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\ValidationException;
use Symfony\Component\HttpFoundation\IpUtils;

class NodeController
{
    public function __construct(private NodeDirectory $directory) {}

    public function index()
    {
        $nodes = $this->directory->nodes();
        $shared = array_count_values(array_merge([], ...array_values($nodes ?? [])));
        $follower = $this->directory->follower();
        // Provider labels belong to this operator's inventory, outside the shared address feed.
        $providers = $follower ? collect() : DB::table('cloud_nodes')->whereNotNull('provider')
            ->orderBy('provider')->pluck('provider', 'hostname');

        try {
            $fleet = app(\App\Services\McpInventory::class)->call(request()->user(), 'pcp_fleet_overview', []);
        } catch (\DomainException) {
            $fleet = null;
        }

        return view('nodes', [
            'fleet' => $fleet,
            'nodes' => $nodes, 'local' => $this->directory->local(),
            'follower' => $follower, 'shared' => $shared, 'providers' => $providers,
        ]);
    }

    public function save(Request $request)
    {
        abort_if($this->directory->follower(), 403);
        $data = $request->validate([
            'hostname' => ['required', 'string', 'max:254'],
            'addresses' => ['required', 'string', 'max:512'],
            'provider' => ['nullable', 'string', 'max:64', 'not_regex:/[<>\p{Cc}\p{Cf}]/u'],
        ]);
        $name = strtolower(rtrim($data['hostname'], '.'));
        if (! SiteDns::publicName($name)) {
            throw ValidationException::withMessages(['hostname' => 'Enter a public node hostname.']);
        }
        $addresses = [];
        foreach (preg_split('/[\s,]+/', $data['addresses'], flags: PREG_SPLIT_NO_EMPTY) as $ip) {
            if (! filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_GLOBAL_RANGE)
                || IpUtils::checkIp($ip, ['224.0.0.0/4', 'ff00::/8'])) {
                throw ValidationException::withMessages(['addresses' => 'Use public IPv4 or IPv6 addresses only.']);
            }
            $addresses[] = inet_ntop(inet_pton($ip));
        }
        $addresses = array_values(array_unique($addresses));
        if (! $addresses || count($addresses) > 8) {
            throw ValidationException::withMessages(['addresses' => 'Enter one to eight public addresses.']);
        }

        $values = ['addresses' => json_encode($addresses, JSON_THROW_ON_ERROR)];
        if (array_key_exists('provider', $data)) {
            $values['provider'] = $data['provider'];
        }
        DB::transaction(function () use ($name, $values) {
            $nodes = DB::table('cloud_nodes');
            if ($nodes->count() >= 128 && ! (clone $nodes)->where('hostname', $name)->exists()) {
                throw ValidationException::withMessages(['hostname' => 'The directory supports 128 hostnames.']);
            }
            $nodes->updateOrInsert(['hostname' => $name], $values);
        });

        return to_route('nodes.index')->with('status', "Saved $name. Public DNS is unchanged.");
    }

    public function remove(string $hostname)
    {
        abort_if($this->directory->follower(), 403);
        DB::transaction(function () use ($hostname) {
            if ($hostname === $this->directory->local() || DB::table('site_destinations')->where('node', $hostname)->exists()) {
                throw ValidationException::withMessages(['hostname' => 'This node is local or still assigned to a site.']);
            }
            abort_unless(DB::table('cloud_nodes')->where('hostname', $hostname)->delete(), 404);
        });

        return to_route('nodes.index')->with('status', "Removed $hostname and revoked its directory access.");
    }

    public function feed(Request $request)
    {
        $token = $request->header('X-PCP-Node-Token');
        abort_unless($request->isSecure() && ! $this->directory->follower()
            && is_string($token) && preg_match('/^[a-f0-9]{64}$/D', $token)
            && DB::table('cloud_nodes')->where('token_hash', hash('sha256', $token))->exists(), 404);

        return response()->json(['nodes' => $this->directory->nodes()], 200, ['Cache-Control' => 'private, no-store']);
    }
}
