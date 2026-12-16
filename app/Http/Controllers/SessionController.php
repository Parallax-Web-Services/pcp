<?php

namespace App\Http\Controllers;

use App\Models\Client;
use App\Models\Operator;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Hash;

class SessionController
{
    public function create()
    {
        return view('login');
    }

    public function store(Request $request)
    {
        $credentials = $request->validate(['username' => 'required|string|max:150', 'password' => 'required|string|max:4096']);
        if (! Auth::attemptWhen($credentials + ['is_active' => true],
            fn (Operator $user) => $user->is_staff || ($user->client && ! $user->client->expired()))) {
            return back()->withErrors(['username' => 'Invalid username or password.'])->onlyInput('username');
        }
        $request->session()->regenerate();
        if (! $request->user()->is_staff) {
            $client = $request->user()->client;
            $request->session()->put('client_version', $client->session_version);
            if ($client->temporary_until) {
                return to_route('password.edit');
            }
        }

        return redirect()->intended('/');
    }

    public function editPassword(Request $request)
    {
        abort_if($request->user()->is_staff, 403);

        return view('clients.password', ['pending' => (bool) $request->user()->client->temporary_until]);
    }

    public function updatePassword(Request $request)
    {
        $user = $request->user();
        abort_if($user->is_staff, 403);
        $fields = $request->validate([
            'current_password' => $user->client->temporary_until ? 'prohibited' : 'required|string|current_password',
            'password' => ['bail', 'required', 'string', 'min:12', 'max:256', 'confirmed',
                function ($attribute, $value, $fail) use ($user) {
                    if (Hash::check($value, $user->password)) {
                        $fail('Choose a new password.');
                    }
                }],
        ]);
        $hash = Hash::make($fields['password']);
        $version = DB::transaction(function () use ($request, $user, $hash) {
            $client = Client::lockForUpdate()->findOrFail($user->id);
            abort_unless($client->session_version === $request->session()->get('client_version')
                && ! $client->expired(), 403);
            $user->password = $hash;
            $user->save();
            $client->temporary_until = null;
            $client->session_version++;
            $client->save();

            return $client->session_version;
        });
        $request->session()->regenerate(true);
        $request->session()->put('client_version', $version);

        return to_route('sites.index')->with('status', 'Your new password is saved.');
    }

    public function destroy(Request $request)
    {
        Auth::logout();
        $request->session()->invalidate();
        $request->session()->regenerateToken();

        return redirect()->route('login');
    }
}
