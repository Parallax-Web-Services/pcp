@extends('layout')
@section('title', 'Operator sign in · Parallax CP')
@section('body')
<section class="login card">
  <p class="eyebrow">Parallax Control Panel</p>
  <h1>Operator sign in</h1>
  <form method="post" action="{{ route('login') }}">
    @csrf
    <label for="username">Username</label>
    <input id="username" name="username" value="{{ old('username') }}" autocomplete="username" maxlength="150" required autofocus>
    <label for="password">Password</label>
    <input id="password" name="password" type="password" autocomplete="current-password" required>
    <button class="primary">Sign in</button>
  </form>
</section>
@endsection
