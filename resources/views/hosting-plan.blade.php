@extends('layout')
@section('title', 'Aperture plan')
@section('body')
<div class="heading"><h1>Servers</h1></div>
@include('partials.server-tabs')
<div class="columns">
  <section class="card padded">
    <h2>Site and origin</h2>
    <form action="{{ route('hosting-plan.preview') }}" method="post">
      @csrf
      <label for="profile">Hosting profile</label>
      <select id="profile" name="profile" required>
        @foreach($profiles as $id => $profile)
          <option value="{{ $id }}" @selected(old('profile', $fields['profile'] ?? 'static') === $id)>{{ $profile['engine'] }}@if($profile['state'] !== 'integration') (blocked)@endif</option>
        @endforeach
      </select>
      <label for="site">Site ID</label>
      <input id="site" name="site" type="text" value="{{ old('site', $fields['site'] ?? '') }}" maxlength="48" required>
      <label for="hostname">Hostname</label>
      <input id="hostname" name="hostname" type="text" value="{{ old('hostname', $fields['hostname'] ?? '') }}" maxlength="254" required>
      <label for="origin">Origin</label>
      <input id="origin" name="origin" type="text" value="{{ old('origin', $fields['origin'] ?? '') }}" maxlength="107" aria-describedby="origin-hint">
      <p id="origin-hint" class="hint">Use a private PHP-FPM socket path or a loopback address such as <code>127.0.0.1:19001</code>. Blocked profiles only need the site ID and hostname.</p>
      <button class="primary">Preview plan</button>
    </form>
  </section>
  @if($plan)
    <section class="card padded">
      @if($plan['status'] === 'blocked')
        <h2>Native origin qualification required</h2>
      @else
        <h2>Proposed configuration</h2>
        <p class="hint">Preview for {{ $plan['hostname'] }}. Applying it requires access to the Aperture host.</p>
        <label for="plan-json">JSON plan</label>
        <textarea id="plan-json" class="plan-json mono" rows="13" readonly spellcheck="false">{{ json_encode($plan, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR) }}</textarea>
      @endif
      <h3>Profile requirements</h3>
      <ul class="records">
        @foreach($plan['requirements'] as $requirement)
          <li>{{ $requirement }}</li>
        @endforeach
      </ul>
    </section>
  @endif
</div>
@endsection
