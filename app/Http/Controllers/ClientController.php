<?php

namespace App\Http\Controllers;

use App\Models\Client;
use App\Models\Operator;
use App\Models\Site;
use App\Models\SiteArchive;
use App\Services\Hosting;
use App\Services\InfinityWorkspace;
use App\Services\NativeHosting;
use App\Services\SiteDomains;
use DomainException;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Crypt;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Hash;
use Illuminate\Support\Facades\Schema;
use Illuminate\Support\Str;
use Illuminate\Validation\Rule;
use Illuminate\Validation\ValidationException;

class ClientController
{
    public function __construct(private SiteDomains $domains) {}

    public function index(InfinityWorkspace $workspace)
    {
        $clients = Client::with('user')->orderBy('name')->get();
        $sites = $clients->flatMap(fn (Client $client) => $client->hosting)->unique()->values();
        $groups = $this->domains->groups($sites);
        $paused = SiteArchive::whereIn('domain', $sites)->pluck('domain');

        $builders = $clients->contains(fn (Client $client) => ! empty($client->builders))
            ? $workspace->sites()->keyBy('grant') : collect();

        return view('clients.index', compact('clients', 'groups', 'paused', 'builders'));
    }

    private function choices(Request $request, ?Client $client = null): array
    {
        $native = app(NativeHosting::class);
        try {
            $domains = $native->enabled() ? $native->domains($request->user()->id) : app(Hosting::class)->domains();
        } catch (DomainException) {
            abort(503, 'The host inventory is unavailable. Try again before changing site access.');
        }
        $paused = SiteArchive::whereIn('domain', $client?->hosting ?? [])->pluck('domain');
        $hosting = Site::pluck('domain')->merge($domains)->diff(SiteArchive::withTrashed()->pluck('domain'))
            ->merge($paused)->unique()->sort()->values();
        // A paused site can retain existing file access, but cannot receive a new grant.
        $fileSites = ! $native->enabled() && Schema::hasColumn('pcp_clients', 'file_domains')
            ? $hosting->diff($paused->diff($client?->file_domains ?? []))->values() : collect();
        $workspace = app(InfinityWorkspace::class);
        $builders = $workspace->sites()->keyBy('grant');

        // Do not silently remove grants from another operator's workspace.
        abort_if($client && $client->builders && ! $workspace->allowed(), 403);

        return compact('hosting', 'builders', 'paused', 'fileSites');
    }

    public function create(Request $request)
    {
        return $this->form($request);
    }

    public function edit(Request $request, Client $client)
    {
        $value = $request->session()->pull('temporary.'.$client->getKey());

        return $this->form($request, $client, $value ? Crypt::decryptString($value) : null);
    }

    private function form(Request $request, ?Client $client = null, ?string $temporary = null)
    {
        $options = $this->choices($request, $client);
        $groups = $this->domains->groups($options['hosting']);
        // Show assigned sites first, retaining the hosting key when a public name changes.
        $assigned = array_fill_keys($client?->hosting ?? [], true);
        $options['hosting'] = $options['hosting']->sortBy(fn ($domain) => [
            ! isset($assigned[$domain]), $groups[$domain]['primary'],
        ]);

        return view('clients.form', compact('client', 'temporary', 'groups') + $options);
    }

    private function assignments(Request $request, Client $client): void
    {
        $options = $this->choices($request, $client->exists ? $client : null);
        $data = $request->validate([
            'name' => 'required|string|max:120',
            'hosting' => 'sometimes|array|list',
            'hosting.*' => ['string', 'distinct', Rule::in($options['hosting']->all())],
            'file_domains' => 'sometimes|array|list',
            'file_domains.*' => ['string', 'distinct', Rule::in($options['fileSites']->all())],
            'builders' => 'sometimes|array|list',
            'builders.*' => ['string', 'distinct', Rule::in($options['builders']->keys()->all())],
        ]);
        $client->name = $data['name'];
        $client->hosting = $data['hosting'] ?? [];
        $files = $data['file_domains'] ?? [];
        if (array_diff($files, $client->hosting)) {
            throw ValidationException::withMessages(['file_domains' => 'Select hosting for each site with file manager access.']);
        }
        if ($options['fileSites']->isNotEmpty()) {
            $client->file_domains = $files;
        } elseif ($client->file_domains !== null) {
            // Native hosting hides file controls. Never retain grants for unassigned sites.
            $client->file_domains = array_values(array_intersect($client->file_domains, $client->hosting));
        }
        $client->builders = $data['builders'] ?? [];
    }

    // Recheck grants under the write lock without holding it during the host inventory request.
    private function saveAssignments(Client $client): void
    {
        $hidden = SiteArchive::withTrashed()->whereIn('domain', $client->hosting)->pluck('domain');
        if ($hidden->isNotEmpty()) {
            $existing = $client->exists ? Client::findOrFail($client->getKey()) : null;
            if ($hidden->diff($existing?->hosting ?? [])->isNotEmpty()
                || $hidden->intersect($client->file_domains ?? [])->diff($existing?->file_domains ?? [])->isNotEmpty()) {
                throw ValidationException::withMessages(['hosting' => 'Site access changed. Reload this client and try again.']);
            }
        }
        $client->save();
    }

    public function store(Request $request)
    {
        $username = $request->validate([
            'username' => ['required', 'string', 'max:100', 'regex:/^[a-zA-Z0-9][a-zA-Z0-9_.@+-]*$/D'],
        ])['username'];
        $client = new Client;
        $this->assignments($request, $client);
        $temporary = Str::random(24);
        $hash = Hash::make($temporary);
        DB::transaction(function () use ($username, $hash, $client) {
            if (Operator::whereRaw('lower(username) = ?', [strtolower($username)])->exists()) {
                throw ValidationException::withMessages(['username' => 'This username is already taken.']);
            }
            $user = new Operator;
            $user->username = $username;
            $user->is_staff = false;
            $user->is_active = true;
            $user->password = $hash;
            $user->save();
            $client->user_id = $user->id;
            $client->temporary_until = now()->addHours(48);
            $this->saveAssignments($client);
        });

        return to_route('clients.edit', $client)->with('status', 'Client account created.')
            ->with('temporary.'.$client->getKey(), Crypt::encryptString($temporary));
    }

    public function update(Request $request, Client $client)
    {
        $this->assignments($request, $client);
        DB::transaction(fn () => $this->saveAssignments($client));

        return to_route('clients.edit', $client)->with('status', 'Client access updated.');
    }

    public function status(Request $request, Client $client)
    {
        $active = $request->validate(['active' => 'required|boolean'])['active'];
        DB::transaction(function () use ($client, $active) {
            $user = $client->user()->where('is_staff', false)->lockForUpdate()->firstOrFail();
            $user->is_active = (bool) $active;
            $user->save();
            $client->increment('session_version');
        });

        return to_route('clients.edit', $client)->with('status', $active ? 'Client enabled.' : 'Client disabled.');
    }

    public function reset(Client $client)
    {
        $temporary = Str::random(24);
        $hash = Hash::make($temporary);
        DB::transaction(function () use ($client, $hash) {
            $user = $client->user()->where('is_staff', false)->lockForUpdate()->firstOrFail();
            $user->password = $hash;
            $user->save();
            $client->increment('session_version', 1, ['temporary_until' => now()->addHours(48)]);
        });

        return to_route('clients.edit', $client)->with('status', 'Password reset. Previous sessions have been revoked.')
            ->with('temporary.'.$client->getKey(), Crypt::encryptString($temporary));
    }
}
