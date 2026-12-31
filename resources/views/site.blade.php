@extends('layout')
@section('title', $names['primary'])
@section('body')
@include('partials.site-header', ['nativeMode' => false])
@if($tab === 'overview')
@include('partials.infinity-link', ['sourceDomain' => $domain, 'sourceAliases' => $names['domains']])
@if($state && auth()->user()->canManageFiles($domain))
  <a class="button primary site-files" href="{{ route('sites.files', $domain) }}"><x-icon name="folder"/> File manager</a>
@endif
<div class="columns">
  <section class="card padded">
    <h2>Hosting</h2>
    <dl class="facts">
      @if(auth()->user()->is_staff)
      <dt>Source</dt><dd>
        @if($site?->batch)
          <a href="{{ route('imports.checklist', [$site->batch, $domain]) }}">{{ $site->batch->document['source'] }} checklist</a>
        @elseif($site)
          Added in {{ $panelBrand->shortName }}
        @elseif($state['migration'] ?? false)
          {{ $state['migration']['platform'] }} · {{ $state['migration']['source'] }}
        @else Local @endif
      </dd>
      @endif
      @if($domain !== $names['primary'])<dt>Hosting record</dt><dd>{{ $domain }}</dd>@endif
      <dt>Domain aliases</dt><dd>{{ implode(', ', $names['aliases']) ?: '—' }}</dd>
      <dt>Requested PHP</dt><dd>{{ $site?->requested_php ?: 'Unspecified' }}</dd>
      @if($state)
        @if($state['active'] ?? false)
          <dt>Current release</dt><dd><a class="mono" href="{{ route('sites.show', [$domain, 'tab' => 'deployments']) }}">{{ substr($state['active'], 0, 12) }}</a></dd>
        @endif
        <dt>Installed runtime</dt><dd>PHP {{ $state['php'] }}</dd>
        <dt>Document root</dt><dd class="mono">{{ $state['webroot'] }}/</dd>
        @if(auth()->user()->is_staff)<dt>Site user / database</dt><dd class="mono">{{ $state['user'] }}</dd>@endif
        <dt>Preview certificate expires</dt><dd>{{ $state['certificate_expires'] }}</dd>
      @endif
    </dl>
    @unless($state)
      <form method="post" action="{{ route('sites.action', $domain) }}">
        @csrf <input type="hidden" name="operation" value="prepare">
        <label for="webroot">Document root within the Git release</label>
        <select name="webroot" id="webroot"><option>public</option><option>public_html</option><option>httpdocs</option></select>
        <p class="hint">Creates an isolated PHP pool, database, and local HTTPS preview.</p>
        <button class="primary">Prepare private site</button>
      </form>
    @endunless
  </section>
  @include('partials.site-resolution')
</div>
@if($canLaunch && ($launch || (empty($state['publicHttps']) && $names['primary'] === $domain)))
  @include('partials.site-launch')
@endif
@elseif($tab === 'backups')
  <section class="card padded">
    <h2>Backups</h2>
    @if($state['backups'] ?? [])
      <ul class="records">@foreach($state['backups'] as $backup)<li class="mono">{{ $backup }}</li>@endforeach</ul>
    @else
      <p class="muted">No backups recorded for this site.</p>
    @endif
    @if(auth()->user()->is_staff && ($state['migration'] ?? false))
      <p class="hint">Imported from a Parachute site package.</p>
    @elseif(auth()->user()->is_staff && ($state['restored_from'] ?? false))
      <p class="hint">Restored from <code>{{ $state['restored_from'] }}</code>.</p>
    @endif
  </section>
@elseif($tab === 'deployments')
  @include('partials.site-deployments')
@elseif($tab === 'schedules')
  @include('schedules')
@elseif($tab === 'domains')
  @include('partials.site-domains')
@elseif($tab === 'settings')
  @include('partials.site-destination')
  @include('partials.archive-site')
@endif
@endsection
