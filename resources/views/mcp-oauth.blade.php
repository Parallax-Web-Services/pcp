@extends('layout')
@section('title', 'Approve MCP connection')
@section('body')
<div class="heading">
  <h1 class="site-name">Connect {{ $client->name }} to {{ $panelBrand->shortName }}?</h1>
  <span class="pill prepared">Read only · 1 hour</span>
</div>
<section class="card padded" aria-labelledby="app">
  <h2 id="app">Verify the app</h2>
  <p class="muted">The app supplied its own name. Continue only if you started this connection and recognize
    <strong class="domain">{{ $origin }}</strong>.</p>
  <dl class="facts">
    <dt>Signed in as</dt><dd>{{ $user->username }}</dd>
    <dt>Return address</dt><dd class="mono">{{ $pending['redirect_uri'] }}</dd>
    <dt>Resource</dt><dd class="mono">{{ $pending['resource'] }}</dd>
  </dl>
  @if(str_starts_with($origin, 'http://'))
    <p class="hint">This address belongs to a local app. Any app on this device could claim that name. Check the port before you approve.</p>
  @endif
  <p>You can revoke access at any time under <a href="{{ route('mcp.index') }}">MCP connections</a>.</p>
</section>
@if($error)<p class="notice error" role="alert">{{ $error }}</p>@endif
<form method="post" action="{{ route('mcp.oauth.consent') }}">
  @csrf
  <input type="hidden" name="request_id" value="{{ $pending['id'] }}">
  <div class="client-grid">
    <section class="card">
      <fieldset class="client-section">
        <legend>Tools to allow</legend>
        <div class="client-options">
          @foreach($tools as $id => $label)
            <label class="client-choice">
              <input type="checkbox" name="tools[]" value="{{ $id }}" @checked($error && in_array($id, (array) request()->post('tools'), true))>
              <span>{{ $label }}
                @if(isset(\App\Models\McpToken::GLOBAL[$id]))<small>All servers · requires all sites</small>@endif
              </span>
            </label>
          @endforeach
        </div>
      </fieldset>
    </section>
    <section class="card">
      <fieldset class="client-section">
        <legend>Sites to share</legend>
        <p class="hint">Choose individual sites, including all their domains, or grant account-wide access.</p>
        <div class="client-options">
          @foreach($sites as $key => $site)
            <label class="client-choice">
              <input type="checkbox" name="sites[]" value="{{ $key }}" @checked($error && in_array($key, (array) request()->post('sites'), true))>
              <span>{{ $site['primary'] }}
                @if(count($site['domains']) > 1)<small>Also {{ implode(', ', array_slice($site['domains'], 1)) }}</small>@endif
              </span>
            </label>
          @endforeach
        </div>
        <label class="client-choice">
          <input type="checkbox" name="all_sites" value="1">
          <span>All current and future sites<small>Includes every site this account can access.</small></span>
        </label>
      </fieldset>
      <div class="client-actions">
        <button name="decision" value="deny">Deny</button>
        <button class="primary" name="decision" value="allow">Allow selected access</button>
      </div>
    </section>
  </div>
</form>
@endsection
