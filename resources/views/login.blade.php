@extends('layout')
@section('title', 'Operator sign in · Parallax CP')
@section('body')
<div class="login-layout">
  <div class="login-intro">
    <h1>Parallax<br><span class="gradient">Control Panel</span></h1>
    <p>Manage hosted sites, deploy Git releases, and migrate accounts with Parachute.</p>
  </div>
  <section class="login card" aria-labelledby="login-title">
   <h2 id="login-title">Operator sign in</h2>
   @foreach($errors->all() as $error) <p class="notice error" role="alert">{{ $error }}</p> @endforeach
   <form method="post" action="{{ route('login') }}">
    @csrf
    <label for="username">Username</label>
    <input id="username" name="username" value="{{ old('username') }}" autocomplete="username" autocapitalize="none" spellcheck="false" maxlength="150" required>
    <label for="password">Password</label>
    <input id="password" name="password" type="password" autocomplete="current-password" required>
    <button class="primary">Sign in <span class="arrow" aria-hidden="true">→</span></button>
   </form>
  </section>
</div>
@endsection
