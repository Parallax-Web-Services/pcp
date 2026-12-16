@extends('layout')
@section('title', 'Sign in · Parallax CP')
@section('body')
<div class="login-layout">
  <div class="login-intro">
    <h1>Parallax<br><span class="gradient">Control Panel</span></h1>
    <p>Manage your hosting, edit your websites, and publish updates.</p>
  </div>
  <section class="login card" aria-labelledby="login-title">
   <h2 id="login-title">Sign in to PCP</h2>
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
