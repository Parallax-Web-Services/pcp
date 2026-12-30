@extends('layout')
@section('title', $names['primary'])
@section('body')
@include('partials.site-header', ['nativeMode' => true])
@if($hostError)<p class="notice error" role="alert">{{ $hostError }}</p>@endif
@if($tab === 'overview')
@include('partials.infinity-link', ['sourceDomain' => $domain, 'sourceAliases' => $names['domains']])
<div class="columns">
  <section class="card padded">
    <h2>Aperture route</h2>
    @if($route['site'] ?? null)
      <dl class="facts"><dt>Site ID</dt><dd class="mono">{{ $route['site'] }}</dd></dl>
      <p class="hint">Activation directs the hostname to its configured worker after a successful readiness check.</p>
      <form method="post" action="{{ route('sites.native.activate', $domain) }}">
        @csrf
        <input type="hidden" name="key" value="{{ $key }}">
        <button class="primary">{{ $retryKey ? 'Retry activation' : 'Activate route' }}</button>
      </form>
    @elseif(!$hostError)
      <p class="muted">Ask the host administrator to configure the exact hostname and origin in Aperture.</p>
      @if(auth()->user()->is_staff)<a class="button" href="{{ route('hosting-plan.show') }}">Open Aperture plan</a>@endif
    @endif
  </section>
  @include('partials.site-resolution')
</div>
  @if($site)
    <section class="card padded">
      <h2>{{ auth()->user()->is_staff && $site->batch ? 'Parachute migration' : 'Site details' }}</h2>
      <dl class="facts">
        @if(auth()->user()->is_staff)<dt>Source</dt><dd>{{ $site->batch?->document['source'] ?? 'Added in '.$panelBrand->shortName }}</dd>@endif
        <dt>Domain aliases</dt><dd>{{ implode(', ', $names['aliases']) ?: '—' }}</dd>
        <dt>Requested PHP</dt><dd>{{ $site->requested_php ?: 'Unspecified' }}</dd>
      </dl>
      @if(auth()->user()->is_staff && $site->batch)<a class="button" href="{{ route('imports.checklist', [$site->batch, $domain]) }}">Open migration checklist</a>@endif
    </section>
  @endif
@if($operation = $route['operation'] ?? null)
  <section class="card padded">
    <h2>Latest activation</h2>
    <dl class="facts">
      <dt>Result</dt><dd>{{ match ($operation['status']) {
        'verified' => 'Route verified',
        'retryable' => 'Retry available',
        default => 'Started'
      } }}</dd>
      <dt>Operation ID</dt><dd class="mono">{{ $operation['id'] }}</dd>
      <dt>Site ID</dt><dd class="mono">{{ $operation['site'] }}</dd>
      <dt>Attempts</dt><dd>{{ $operation['attempts'] }}</dd>
      <dt>Last checked (UTC)</dt><dd>{{ \Carbon\CarbonImmutable::parse($operation['updated_at'])->utc()->format('M j, Y H:i:s') }}</dd>
      @if($operation['error'])<dt>Host response</dt><dd>{{ $operation['error'] }}</dd>@endif
    </dl>
  </section>
@endif
@elseif($tab === 'domains')
  @include('partials.site-domains')
@elseif($tab === 'settings')
  @include('partials.site-destination')
  @include('partials.archive-site')
@endif
@endsection
