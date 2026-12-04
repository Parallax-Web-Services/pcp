<?php

namespace App\Http\Controllers;

use Illuminate\Http\Request;
use Illuminate\Support\Facades\Auth;

class SessionController
{
    public function create()
    {
        return view('login');
    }

    public function store(Request $request)
    {
        $credentials = $request->validate(['username' => 'required|string|max:150', 'password' => 'required|string|max:4096']);
        if (! Auth::attempt($credentials + ['is_active' => true, 'is_staff' => true])) {
            return back()->withErrors(['username' => 'Invalid username or password.'])->onlyInput('username');
        }
        $request->session()->regenerate();

        return redirect()->intended('/');
    }

    public function destroy(Request $request)
    {
        Auth::logout();
        $request->session()->invalidate();
        $request->session()->regenerateToken();

        return redirect()->route('login');
    }
}
