@extends('layout')
@section('title', 'Sign in')
@section('body')
<div class="login-layout">
  <div class="login-intro">
    @if($panelBrand->settings)
      <h1 class="gradient">{{ $panelBrand->name }}</h1>
    @else
      <h1>Parallax<br><span class="gradient">Control Panel</span></h1>
    @endif
    <p>{{ $panelBrand->settings->welcome ?? \App\Services\PanelBrand::WELCOME }}</p>
  </div>
  <section class="login card" aria-labelledby="login-title">
   <h2 id="login-title">Sign in to {{ $panelBrand->shortName }}</h2>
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
