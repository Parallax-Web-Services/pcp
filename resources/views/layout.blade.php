<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="csrf-token" content="{{ csrf_token() }}">
  <title>@hasSection('title')@yield('title') · @endif{{ $panelBrand->title }}</title>
  <link rel="icon" href="{{ $panelBrand->url('favicon') }}">
  <link rel="stylesheet" href="{{ asset('style.css') }}?v={{ filemtime(public_path('style.css')) }}">
  @if($panelBrand->settings)<link rel="stylesheet" href="{{ $panelBrand->url('theme.css') }}">@endif
  <link rel="stylesheet" href="{{ asset('hedwig.css') }}">
  @if(request()->routeIs('imports.*','transfers.*'))<script src="{{ asset('transfers.js') }}" defer></script>@endif
  @auth <script src="{{ asset('workspace.js') }}?v={{ filemtime(public_path('workspace.js')) }}" defer></script> @endauth
</head>
<body @class(['workspace' => auth()->check(), 'custom-brand' => $panelBrand->settings !== null])>
<a class="skip" href="#main">Skip to content</a>
<header class="{{ auth()->check() ? 'sidebar' : 'bar' }}">
 <div class="{{ auth()->check() ? 'workspace-head' : 'shell nav-inner' }}">
  <a class="brand" href="{{ route('sites.index') }}" aria-label="{{ $panelBrand->name }} home">
    <img src="{{ $panelBrand->url('logo') }}" alt="" width="51" height="51">
    <span class="wordmark">{{ $panelBrand->shortName }}@if($panelBrand->organization !== null)<small>by <b>{{ $panelBrand->organization }}</b></small>@endif</span>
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
  @if($panelBrand->settings?->support_email)
    <footer class="panel-support">Need help? <a href="mailto:{{ $panelBrand->settings->support_email }}">{{ $panelBrand->settings->support_email }}</a></footer>
  @endif
</main>
</body>
</html>
