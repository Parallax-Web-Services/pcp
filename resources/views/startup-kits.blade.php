@extends('layout')
@section('title', 'Startup kits')
@section('body')
<div class="heading"><h1>Startup kits</h1><a href="{{ route('branding.edit') }}">Branding</a></div>
<nav class="site-tabs" aria-label="Startup kits">
  @foreach($kits as $id => $option)
    <a href="{{ route('kits.index', ['kit' => $id]) }}" @if($kit === $id) aria-current="page" @endif>{{ $option['title'] }}</a>
  @endforeach
</nav>
<section class="card startup-kit">
  <div class="toolbar">
    <div>
      <h2>{{ $kits[$kit]['goal'] }}</h2>
      <p class="hint">Track your own progress. Checking off a step leaves customer accounts and hosting unchanged.</p>
    </div>
    <span class="pill {{ count($done) === count($steps) ? 'live' : 'prepared' }}" role="status">{{ count($done) }} of {{ count($steps) }} complete</span>
  </div>
  <ol>
    @foreach($steps as $id => [$title, $instructions, $route, $action])
    <li id="{{ $id }}">
      <div class="kit-step">
        <div>
          <h3>{{ $title }}</h3>
          <p class="hint">{{ $instructions }}</p>
          <a href="{{ route($route) }}">{{ $action }} <span aria-hidden="true">→</span></a>
        </div>
        <form method="post" action="{{ route('kits.update', [$kit, $id]) }}">
          @csrf
          <button name="complete" value="{{ in_array($id, $done, true) ? '0' : '1' }}" aria-pressed="{{ in_array($id, $done, true) ? 'true' : 'false' }}" aria-label="Complete {{ $title }}">
            {{ in_array($id, $done, true) ? '✓ Done' : 'Mark done' }}
          </button>
        </form>
      </div>
    </li>
    @endforeach
  </ol>
</section>
@endsection
