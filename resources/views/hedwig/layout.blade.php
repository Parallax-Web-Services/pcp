@extends('layout')
@section('title', 'HEDWIG · Parallax Control Panel')
@section('body')
<div class="hw">
  <div class="hw-title">
    <div class="hw-brand">
      <svg width="56" height="56" viewBox="0 0 56 56" fill="none" aria-hidden="true">
        <path d="M4 8 19 15Q28 11 37 15L52 8 48 30Q46 42 28 51 10 42 8 30Z" fill="#241938" stroke="#b989fc" stroke-width="2.5" stroke-linejoin="round"/>
        <path d="m6 12 22 20 22-20M13 37l8-8m22 8-8-8" stroke="#cfa4ff" stroke-width="2.5"/>
        <path d="m23 33 5 8 5-8-5 2Z" fill="#ffc587"/>
        <circle cx="18" cy="23" r="3.5" fill="#f5eaff"/><circle cx="38" cy="23" r="3.5" fill="#f5eaff"/>
      </svg>
      <div><h1>HEDWIG</h1><p>Outbound mail</p></div>
    </div>
    <nav aria-label="HEDWIG">
      <a href="{{ route('hedwig.index') }}" @if(request()->routeIs('hedwig.index')) aria-current="page" @endif>Overview</a>
      <a href="{{ route('hedwig.domains.index') }}" @if(request()->routeIs('hedwig.domains.*')) aria-current="page" @endif>Domains</a>
      <a href="{{ route('hedwig.events') }}" @if(request()->routeIs('hedwig.events', 'hedwig.message')) aria-current="page" @endif>Message log</a>
    </nav>
  </div>
  @yield('mail')
</div>
@endsection
