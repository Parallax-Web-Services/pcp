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
      <div class="add-site-actions">
        <button class="primary" type="submit">Add site</button>
        <a class="button" href="{{ route('sites.index') }}">Cancel</a>
      </div>
    </form>
    <aside class="add-site-note">
      <h2>What happens next?</h2>
      <p>{{ $panelBrand->shortName }} adds this site to your directory. You can then {{ $nativeMode ? 'review its Aperture route' : 'prepare private hosting and choose a document root' }}.</p>
      <p>Adding a site leaves DNS and public traffic unchanged.</p>
      <a href="{{ route('imports.index') }}">Import an existing site instead</a>
    </aside>
  </div>
</div>
@endsection
