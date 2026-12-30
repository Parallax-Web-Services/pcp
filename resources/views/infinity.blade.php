@extends('layout')
@section('title', 'Infinity Builder · Parallax CP')
@section('body')
<div class="heading">
  <h1>Infinity Builder</h1>
  @if(auth()->user()->is_staff)
    <a class="button primary" href="{{ route('infinity.studio', ['new' => 1]) }}">+ New {{ $edition }} site</a>
  @endif
</div>
<section class="builder-list" aria-label="Builder sites">
  @forelse($sites as $slug => $site)
    @php($link = $links[$slug] ?? [])
    <article id="site-{{ $slug }}" class="card builder-card">
      <header>
        <div class="builder-symbol" aria-hidden="true">∞</div>
        <div><div class="builder-edition">{{ $edition }} edition</div><h2>{{ $site['name'] }}</h2></div>
        <span class="pill {{ $site['published'] === $site['version'] ? 'live' : '' }}">
          {{ $site['published'] === $site['version'] ? 'Published' : 'Draft' }} v{{ $site['version'] }}
        </span>
      </header>
      <dl class="builder-details">
        <div><dt>Primary domain</dt><dd>{{ $site['primary'] ?? 'Unassigned' }}</dd></div>
        @if(count($site['domains']) > 1)
          <div><dt>Aliases</dt><dd>{{ implode(', ', array_diff($site['domains'], [$site['primary']])) }}</dd></div>
        @endif
        @if(isset($link['hosting']))
          <div><dt>Hosting</dt><dd><a href="{{ $link['hosting']['url'] }}">{{ $link['hosting']['name'] }}</a></dd></div>
        @endif
        @if(isset($link['review']))
          <div><dt>Parachute review</dt><dd><a href="{{ $link['review']['url'] }}">{{ $link['review']['name'] }}</a> · {{ $link['review']['server'] }}</dd></div>
        @endif
      </dl>
      <footer>
        <a class="button primary" href="{{ route('infinity.studio', $slug) }}">Edit site</a>
        <a class="button" href="{{ route('infinity.preview', $slug) }}" target="_blank" rel="noopener">Preview</a>
        @if(auth()->user()->is_staff && !$site['domains'])
          <a class="button" href="{{ route('infinity.studio', ['site' => $slug, 'domains' => 1]) }}">Assign a domain</a>
        @elseif(auth()->user()->is_staff && !isset($link['hosting']))
          <a class="button" href="{{ route('sites.create', ['draft' => $slug]) }}">Add to Sites</a>
        @endif
      </footer>
    </article>
  @empty
    @if(auth()->user()->is_staff)
      <div class="card empty"><h2>Build your first site</h2><p>Create a {{ $edition }} site to start a private draft.</p></div>
    @else
      <div class="card empty"><h2>No builder sites assigned</h2></div>
    @endif
  @endforelse
</section>
@endsection
