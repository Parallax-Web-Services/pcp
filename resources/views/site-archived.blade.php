@extends('layout')
@section('title', $names['primary'].' · Archived')
@section('body')
<a class="back" href="{{ route('sites.archived') }}">← Archived sites</a>
<div class="heading"><h1 class="site-name">{{ $names['primary'] }}</h1><span class="pill">Archived</span></div>
<div class="columns">
  <section class="card padded">
    <h2>Restore site</h2>
    <dl class="facts">
      <dt>Archived (UTC)</dt><dd>{{ $archive->archived_at->utc()->format('M j, Y H:i') }}</dd>
      <dt>Operator</dt><dd>{{ $archive->operator?->username ?? '—' }}</dd>
      @if($names['primary'] !== $domain)<dt>Hosting record</dt><dd>{{ $domain }}</dd>@endif
      <dt>Aliases</dt><dd>{{ implode(', ', $names['aliases']) ?: '—' }}</dd>
    </dl>
    <p class="muted">Return this site to the directory and resume hosting access for assigned clients.</p>
    <form method="post" action="{{ route('sites.restore', [$domain, $archive->id]) }}">
      @csrf <button class="primary">Restore site</button>
    </form>
  </section>
  <section class="card padded delete-site" id="delete">
    <h2>Delete from {{ $panelBrand->shortName }}</h2>
    <p class="muted">Permanently remove this directory entry, its aliases and client hosting assignments. You can’t restore the entry after deletion.</p>
    <p>Hosting, files, databases, backups, scheduled jobs, DNS and Infinity projects stay in place. The website may still be online.</p>
    <form method="post" action="{{ route('sites.destroy', [$domain, $archive->id]) }}">
      @csrf @method('DELETE')
      <label for="confirmation">Type <strong>{{ $domain }}</strong> to confirm</label>
      <input id="confirmation" name="confirmation" required maxlength="253" autocomplete="off" autocapitalize="none" spellcheck="false" @error('confirmation') aria-invalid="true" @enderror>
      <div class="site-tools">
        <button>Delete from {{ $panelBrand->shortName }}</button>
        <a href="{{ route('sites.archived') }}">Cancel</a>
      </div>
    </form>
  </section>
</div>
@endsection
