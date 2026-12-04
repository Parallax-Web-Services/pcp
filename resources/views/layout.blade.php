<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="csrf-token" content="{{ csrf_token() }}">
  <title>@yield('title', 'Parallax CP')</title>
  <link rel="stylesheet" href="{{ asset('style.css') }}">
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="bar">
  <a class="brand" href="{{ route('sites.index') }}"><span class="mark" aria-hidden="true"><i></i><i></i><i></i></span>Parallax <b>CP</b></a>
  @auth
    <nav aria-label="Main navigation">
      <a href="{{ route('sites.index') }}" @if(request()->routeIs('sites.*')) aria-current="page" @endif>Sites</a>
      <a href="{{ route('imports.index') }}" @if(request()->routeIs('imports.*')) aria-current="page" @endif>Parachute imports</a>
    </nav>
    <div class="account">
      <span>{{ auth()->user()->username }}</span>
      <form action="{{ route('logout') }}" method="post">@csrf <button class="quiet">Sign out</button></form>
    </div>
  @endauth
</header>
<main id="main">
  @if(session('status')) <p class="notice success" role="status">{{ session('status') }}</p> @endif
  @foreach($errors->all() as $error) <p class="notice error" role="alert">{{ $error }}</p> @endforeach
  @yield('body')
</main>
</body>
</html>
