@extends('hedwig.layout')
@section('mail')
<div class="hw-domain-grid">
  <section class="card hw-box">
    <h2>Add sender domain</h2>
    <p>Enter the part after the &#64; in your From address. A subdomain can have its own signing key.</p>
    <form method="post" action="{{ route('hedwig.domains.store') }}" class="hw-create">
      @csrf
      <label for="domain">Sender domain</label>
      <input id="domain" name="domain" type="text" value="{{ is_string(old('domain')) ? old('domain') : '' }}" placeholder="example.com" required maxlength="254" autocapitalize="none" spellcheck="false">
      <label for="selector">DKIM selector</label>
      <input id="selector" name="selector" value="{{ is_string(old('selector')) ? old('selector') : config('hedwig.selector') }}" required maxlength="63" spellcheck="false" autocapitalize="none">
      <p>Use a new selector if another mail service already uses this name.</p>
      <button class="primary">Add domain</button>
    </form>
    <p>Adding a domain prepares DNS instructions. It leaves DNS and delivery settings unchanged.</p>
  </section>
  <section class="card">
    <div class="toolbar"><h2>Sender domains</h2><span>{{ $domains->total() }} total</span></div>
    @foreach($domains as $domain)
      <a class="hw-domain-row" href="{{ route('hedwig.domains.show', $domain->id) }}">
        <div><strong>{{ $domain->domain }}</strong><p>Selector {{ $domain->selector }} · {{ $domain->public_key ? 'Public key ready' : 'Key pending' }}</p></div>
        <span>DNS setup →</span>
      </a>
    @endforeach
    @if($domains->hasPages())
      <nav class="hw-meta" aria-label="Sender domain pages">
        @if($domains->previousPageUrl())<a href="{{ $domains->previousPageUrl() }}">← Previous</a>@endif
        @if($domains->nextPageUrl())<a href="{{ $domains->nextPageUrl() }}">Next →</a>@endif
      </nav>
    @endif
  </section>
</div>
@endsection
