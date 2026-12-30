@extends('layout')
@section('title', ($client?->name ?? 'Add client'))
@section('body')
<a class="back" href="{{ route('clients.index') }}">← Clients</a>
<div class="heading">
  <h1 class="site-name">{{ $client?->name ?? 'Add client' }}</h1>
  @if($client)<span class="pill {{ $client->status() === 'Active' ? 'live' : '' }}">{{ $client->status() }}</span>@endif
</div>
@if(!empty($temporary))
  <section class="card padded client-secret" aria-labelledby="first-login">
    <h2 id="first-login">First sign-in</h2>
    <p>Copy this temporary password now. It is shown once and expires in 48 hours. Share it privately with the client.</p>
    <dl class="facts">
      <dt>Sign-in page</dt><dd>{{ route('login') }}</dd>
      <dt>Username</dt><dd>{{ $client->user->username }}</dd>
      <dt>Temporary password</dt><dd><code id="temporary-password">{{ $temporary }}</code></dd>
    </dl>
  </section>
@endif
<form method="post" action="{{ $client ? route('clients.update', $client) : route('clients.store') }}">
  @csrf
  @if($client) @method('PUT') @endif
  <div class="client-grid">
    <section class="card padded client-profile">
      <h2>Account</h2>
      <label for="name">Client name</label>
      <input id="name" name="name" required maxlength="120" value="{{ old('name', $client?->name) }}" autocomplete="off">
      <label for="username">Username</label>
      @if($client)
        <input id="username" value="{{ $client->user->username }}" readonly>
      @else
        <input id="username" name="username" required maxlength="100" value="{{ old('username') }}" autocomplete="off" autocapitalize="none" spellcheck="false" aria-describedby="username-help">
        <p class="hint" id="username-help">Use a username or email address without spaces. {{ $panelBrand->shortName }} will generate a temporary password.</p>
      @endif
      <p class="hint">Clients choose a password at first sign-in. Only operators can add sites, manage accounts or run imports.</p>
    </section>
    <section class="card client-permissions" aria-label="Site access">
      <div class="toolbar">
        <h2>Site access</h2>
        @if($client)
          <a class="button" href="{{ route('sites.create', ['client' => $client->getKey()]) }}"><span aria-hidden="true">+</span> Add site</a>
        @endif
      </div>
      <fieldset class="client-section">
        <legend>Hosting</legend>
        <p class="hint">Select sites to grant access to all their domains. Clients can activate releases and manage scheduled jobs for each selected site.</p>
        <div class="client-options client-hosting-options">
          @forelse($hosting as $site)
            @php($group = $groups[$site])
            <div class="client-choice client-site-choice">
              <label>
                <input type="checkbox" name="hosting[]" value="{{ $site }}" @checked(in_array($site, (array) old('hosting', $errors->any() ? [] : ($client?->hosting ?? [])), true))>
                <span>
                  {{ $group['primary'] }}
                  @if($group['aliases'])<small>Also {{ implode(', ', $group['aliases']) }}</small>@endif
                  @if($paused->containsStrict($site))<small>Archived · access paused</small>@endif
                </span>
              </label>
              @unless($paused->containsStrict($site))
                <a href="{{ route('sites.show', [$site, 'tab' => 'domains']) }}" aria-label="Manage domains for {{ $group['primary'] }}">Manage domains</a>
              @endunless
            </div>
          @empty
            <p class="muted">No sites available.</p>
          @endforelse
        </div>
      </fieldset>
      @if($fileSites->isNotEmpty())
        <fieldset class="client-section">
          <legend>File manager</legend>
          <p class="hint">Also select Hosting for each site. Grant this only to trusted developers. They can read files and publish PHP code with access to the site’s database.</p>
          <div class="client-options">
            @foreach($fileSites as $site)
              <label class="client-choice">
                <input type="checkbox" name="file_domains[]" value="{{ $site }}" @checked(in_array($site, (array) old('file_domains', $errors->any() ? [] : ($client?->file_domains ?? [])), true))>
                <span>{{ $groups[$site]['primary'] }}
                  @if($paused->containsStrict($site))<small>Archived · access paused</small>@endif
                </span>
              </label>
            @endforeach
          </div>
        </fieldset>
      @endif
      <fieldset class="client-section">
        <legend>Infinity Builder</legend>
        <p class="hint">Give separate access to edit drafts, manage photos, restore versions and publish selected projects.</p>
        <div class="client-options">
          @forelse($builders as $key => $choice)
            <label class="client-choice">
              <input type="checkbox" name="builders[]" value="{{ $key }}" @checked(in_array($key, (array) old('builders', $errors->any() ? [] : ($client?->builders ?? [])), true))>
              <span>{{ $choice['name'] }} <small>{{ implode(', ', $choice['domains']) ?: $choice['slug'] }}</small></span>
            </label>
          @empty
            <p class="muted">No projects available.</p>
          @endforelse
        </div>
      </fieldset>
      <div class="client-actions">
        <button class="primary">{{ $client ? 'Save changes' : 'Create client' }}</button>
        <a class="button" href="{{ route('clients.index') }}">Cancel</a>
      </div>
    </section>
  </div>
</form>
@if($client)
  <section class="card padded client-access">
    <h2>Sign-in access</h2>
    <div>
      <p>{{ $client->user->is_active ? 'Disabling this account ends its sessions and keeps its site assignments.' : 'Enable this account to allow sign-in with its existing assignments.' }}</p>
      <form method="post" action="{{ route('clients.status', $client) }}">@csrf
        <button name="active" value="{{ (int) ! $client->user->is_active }}">{{ $client->user->is_active ? 'Disable account' : 'Enable account' }}</button>
      </form>
    </div>
    <details>
      <summary>Reset password</summary>
      <p>This ends all client sessions and replaces the current password. Copy the new temporary password on the next screen.</p>
      <form method="post" action="{{ route('clients.reset', $client) }}">@csrf
        <button>Generate temporary password</button>
      </form>
    </details>
  </section>
@endif
@endsection
