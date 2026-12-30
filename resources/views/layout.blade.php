<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="csrf-token" content="{{ csrf_token() }}">
  <title>@yield('title', 'Parallax CP')</title>
  <link rel="icon" type="image/svg+xml" href="{{ asset('parallax-mark.svg') }}">
  <link rel="stylesheet" href="{{ asset('style.css') }}">
  <link rel="stylesheet" href="{{ asset('hedwig.css') }}">
  @if(request()->routeIs('imports.*','transfers.*'))<script src="{{ asset('transfers.js') }}" defer></script>@endif
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="bar">
 <div class="shell nav-inner">
  <a class="brand" href="{{ route('sites.index') }}" aria-label="Parallax Control Panel home">
    <img src="{{ asset('parallax-mark.svg') }}" alt="" width="51" height="51">
    <span class="wordmark">PCP<small>by <b>Parallax</b></small></span>
  </a>
  @auth
   @if(auth()->user()->is_staff || !auth()->user()->client->temporary_until)
    <nav aria-label="Main navigation">
      @if(auth()->user()->is_staff)
        <a href="{{ route('hedwig.index') }}" @if(request()->routeIs('hedwig.*')) aria-current="page" @endif>HEDWIG</a>
      @endif
      <a href="{{ route('sites.index') }}" @if(request()->routeIs('sites.*')) aria-current="page" @endif>Sites</a>
      @if(app(\App\Services\InfinityWorkspace::class)->allowed())
        <a href="{{ route('infinity.index') }}" @if(request()->routeIs('infinity.*')) aria-current="page" @endif>Infinity Builder</a>
      @endif
      @if(auth()->user()->is_staff)
        <a href="{{ route('clients.index') }}" @if(request()->routeIs('clients.*')) aria-current="page" @endif>Clients</a>
        <a href="{{ route('imports.index') }}" @if(request()->routeIs('imports.*','transfers.*')) aria-current="page" @endif>Parachute imports</a>
        <a href="{{ route('hosting-plan.show') }}" @if(request()->routeIs('hosting-plan.*')) aria-current="page" @endif>Aperture plan</a>
      @else
        <a href="{{ route('password.edit') }}" @if(request()->routeIs('password.*')) aria-current="page" @endif>My account</a>
      @endif
    </nav>
   @endif
    <div class="account">
      <span>{{ auth()->user()->username }}</span>
      <form action="{{ route('logout') }}" method="post">@csrf <button class="quiet">Sign out</button></form>
    </div>
  @endauth
 </div>
</header>
<main class="shell" id="main">
  @if(session('status')) <p class="notice success" role="status">{{ session('status') }}</p> @endif
  @auth @foreach($errors->all() as $error) <p class="notice error" role="alert">{{ $error }}</p> @endforeach @endauth
  @yield('body')
</main>
</body>
</html>
