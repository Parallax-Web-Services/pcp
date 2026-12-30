<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="csrf-token" content="{{ csrf_token() }}">
  <title>@yield('title', 'Parallax CP')</title>
  <link rel="icon" type="image/svg+xml" href="{{ asset('parallax-mark.svg') }}">
  <link rel="stylesheet" href="{{ asset('style.css') }}?v={{ filemtime(public_path('style.css')) }}">
  <link rel="stylesheet" href="{{ asset('hedwig.css') }}">
  @if(request()->routeIs('imports.*','transfers.*'))<script src="{{ asset('transfers.js') }}" defer></script>@endif
  @auth <script src="{{ asset('workspace.js') }}?v={{ filemtime(public_path('workspace.js')) }}" defer></script> @endauth
</head>
<body @auth class="workspace" @endauth>
<a class="skip" href="#main">Skip to content</a>
<header class="{{ auth()->check() ? 'sidebar' : 'bar' }}">
 <div class="{{ auth()->check() ? 'workspace-head' : 'shell nav-inner' }}">
  <a class="brand" href="{{ route('sites.index') }}" aria-label="Parallax Control Panel home">
    <img src="{{ asset('parallax-mark.svg') }}" alt="" width="51" height="51">
    <span class="wordmark">PCP<small>by <b>Parallax</b></small></span>
  </a>
  @auth
    <button type="button" class="menu-toggle" aria-controls="workspace-menu" aria-expanded="false" hidden><x-icon name="menu"/> Menu</button>
  @endauth
 </div>
 @auth @include('partials.workspace-menu', ['user' => auth()->user()]) @endauth
</header>
<main class="shell" id="main">
  @if(session('status')) <p class="notice success" role="status">{{ session('status') }}</p> @endif
  @auth @foreach($errors->all() as $error) <p class="notice error" role="alert">{{ $error }}</p> @endforeach @endauth
  @yield('body')
</main>
</body>
</html>
