@extends('layout')
@section('title', 'My account · Parallax CP')
@section('body')
<div class="client-password">
  <div class="heading"><h1>{{ $pending ? 'Set your password' : 'My account' }}</h1></div>
  <form class="card padded" method="post" action="{{ route('password.update') }}">
    @csrf
    <h2>{{ auth()->user()->client->name }}</h2>
    <p class="hint">{{ $pending ? 'Choose a password to finish signing in.' : 'Change your password and sign out of other sessions.' }}</p>
    <input type="hidden" autocomplete="username" value="{{ auth()->user()->username }}">
    @unless($pending)
      <label for="current_password">Current password</label>
      <input type="password" id="current_password" name="current_password" required autocomplete="current-password">
    @endunless
    <label for="password">New password</label>
    <input type="password" id="password" name="password" required autocomplete="new-password" minlength="12" maxlength="256" aria-describedby="password-help">
    <p class="hint" id="password-help">Use at least 12 characters.</p>
    <label for="confirmation">Confirm new password</label>
    <input type="password" name="password_confirmation" id="confirmation" required autocomplete="new-password" minlength="12" maxlength="256">
    <button class="primary">Save password</button>
  </form>
</div>
@endsection
