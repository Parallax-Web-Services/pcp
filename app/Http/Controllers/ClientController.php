<?php

namespace App\Http\Controllers;

use App\Models\Client;
use App\Models\Operator;
use App\Models\Site;
use App\Services\Hosting;
use App\Services\InfinityWorkspace;
use App\Services\NativeHosting;
use DomainException;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Crypt;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Hash;
use Illuminate\Support\Str;
use Illuminate\Validation\Rule;
use Illuminate\Validation\ValidationException;

class ClientController
{
    public function index()
    {
        return view('clients.index', [
            'clients' => Client::with('user')->orderBy('name')->get(),
        ]);
    }

    private function choices(Request $request, ?Client $client = null): array
    {
        $native = app(NativeHosting::class);
        try {
            $domains = $native->enabled() ? $native->domains($request->user()->id) : app(Hosting::class)->domains();
        } catch (DomainException) {
            abort(503, 'The host inventory is unavailable. Try again before changing site access.');
        }
        $hosting = Site::pluck('domain')->merge($domains)->unique()->sort()->values();
        $workspace = app(InfinityWorkspace::class);
        $builders = $workspace->sites()->keyBy('grant');

        // Do not silently remove grants from another operator's workspace.
        abort_if($client && $client->builders && ! $workspace->allowed(), 403);

        return compact('hosting', 'builders');
    }

    public function create(Request $request)
    {
        return view('clients.form', ['client' => null, ...$this->choices($request)]);
    }

    public function edit(Request $request, Client $client)
    {
        $value = $request->session()->pull('temporary.'.$client->getKey());

        return view('clients.form', [
            'client' => $client, 'temporary' => $value ? Crypt::decryptString($value) : null,
            ...$this->choices($request, $client),
        ]);
    }

    private function assignments(Request $request, Client $client): void
    {
        $options = $this->choices($request, $client->exists ? $client : null);
        $data = $request->validate([
            'name' => 'required|string|max:120',
            'hosting' => 'sometimes|array|list',
            'hosting.*' => ['string', 'distinct', Rule::in($options['hosting']->all())],
            'file_domains' => 'sometimes|array|list',
            'file_domains.*' => ['string', 'distinct', Rule::in($request->array('hosting'))],
            'builders' => 'sometimes|array|list',
            'builders.*' => ['string', 'distinct', Rule::in($options['builders']->keys()->all())],
        ]);
        $client->name = $data['name'];
        $client->hosting = $data['hosting'] ?? [];
        $client->file_domains = $data['file_domains'] ?? [];
        $client->builders = $data['builders'] ?? [];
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
            $client->save();
        });

        return to_route('clients.edit', $client)->with('status', 'Client account created.')
            ->with('temporary.'.$client->getKey(), Crypt::encryptString($temporary));
    }

    public function update(Request $request, Client $client)
    {
        $this->assignments($request, $client);
        $client->save();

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
