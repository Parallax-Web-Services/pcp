@extends('layout')
@section('title', 'Add site')
@section('body')
<div class="add-site">
  <a class="back" href="{{ route('sites.index') }}">← Sites</a>
  <div class="heading"><h1>Add site</h1></div>
  <div class="add-site-layout">
    <form class="card padded add-site-form" method="post" action="{{ route('sites.store') }}">
      @csrf
      @if($draft)<p class="eyebrow">Infinity Builder</p><h2>{{ $draft['name'] }}</h2>@endif
      <label for="domain">Primary domain</label>
      <input id="domain" name="domain" required maxlength="254" value="{{ old('domain', $draft['primary'] ?? '') }}"
          placeholder="example.org" autocomplete="off" autocapitalize="none" spellcheck="false" aria-describedby="domain-hint" @error('domain') aria-invalid="true" @enderror>
      <p id="domain-hint" class="hint">Enter the domain or subdomain visitors will use.</p>
      <label for="aliases">Domain aliases <span class="muted">(optional)</span></label>
      <textarea id="aliases" name="aliases" maxlength="8192" rows="3" placeholder="www.example.org"
          autocomplete="off" autocapitalize="none" spellcheck="false" aria-describedby="alias-hint" @error('aliases') aria-invalid="true" @enderror>{{ old('aliases', implode("\n", array_diff($draft['domains'] ?? [], [$draft['primary'] ?? null]))) }}</textarea>
      <p id="alias-hint" class="hint">Separate additional names with commas or new lines.</p>
      @if($clients->isNotEmpty())
        <label for="client">Client account <span class="muted">(optional)</span></label>
        <select name="client" id="client">
          <option value="">No assignment</option>
          @foreach($clients as $account)
            <option value="{{ $account->getKey() }}" @selected((string) old('client', $selectedClient) === (string) $account->getKey())>{{ $account->name }} · {{ $account->user->username }}</option>
          @endforeach
        </select>
        <p class="hint">Give this client hosting access to the site and all its domains. Their existing sites stay assigned.</p>
      @endif
      @unless($nativeMode)
        <label for="setup">Hosting setup</label>
        <select name="setup" id="setup">
          <option value="directory">Directory only</option>
          <option value="private" @selected(old('setup') === 'private')>Prepare private hosting</option>
          @if($canLaunch)<option value="public" @selected(old('setup') === 'public')>Hosting + automatic HTTPS</option>@endif
        </select>
        <div id="setup-root">
          <label for="webroot">Document root within each release</label>
          <select name="webroot" id="webroot">
            @foreach(['public', 'public_html', 'httpdocs'] as $root)
              <option @selected(old('webroot') === $root)>{{ $root }}</option>
            @endforeach
          </select>
        </div>
        @if($canLaunch)<p class="hint" id="setup-public">This authorizes publication when a release passes its checks and you verify DNS for every name. Aliases will redirect to the primary domain.</p>@endif
      @endunless
      <div class="add-site-actions">
        <button class="primary" type="submit">Add site</button>
        <a class="button" href="{{ route('sites.index') }}">Cancel</a>
      </div>
    </form>
    <aside class="add-site-note">
      <h2>What happens next?</h2>
      <p>{{ $panelBrand->shortName }} adds this site to your directory. @if($nativeMode)You can then review its Aperture route.@else Private hosting also creates an isolated PHP pool, a database and a local HTTPS preview.@endif</p>
      @if($canLaunch)
        <p>Automatic HTTPS gives you DNS records to add at your provider. Once verified, the server can issue a certificate and publish your site.</p>
      @else
        <p>Adding a site leaves DNS and public traffic unchanged.</p>
      @endif
      <a href="{{ route('imports.index') }}">Import an existing site instead</a>
    </aside>
  </div>
</div>
@endsection
