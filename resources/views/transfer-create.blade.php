@extends('layout')
@section('title','Transfer a cPanel website')
@section('body')
<div class="transfer-shell"><a class="back icon-link" href="{{ route('imports.index') }}"><x-icon name="left"/> Parachute imports</a>
<header class="review-heading"><div><p class="eyebrow"><x-icon name="shield"/> Private transfer</p><h1>{{ $mode==='backup' ? 'Restore a backup' : 'Transfer a live account' }}</h1></div></header>
<div class="card transfer-card">
<form class="transfer-fields" method="post" action="{{ route('transfers.store') }}" enctype="multipart/form-data" @if($mode==='backup') data-backup-upload @endif>
@csrf<input type="hidden" name="token" value="{{ $token }}">
@if($mode==='backup')
  <input type="hidden" name="mode" value="backup">
  <label>cPanel full-account backup<input type="file" name="backup" accept=".tar.gz,.tgz,.tar" required></label>
  <p class="hint">Select the account archive from cPanel. Keep this tab open until the upload finishes.</p>
@else
  @if($connected)
    <label>Source connection<select name="mode" data-source-kind><option value="connected">Connected cPanel site</option><option value="account">Another SSH account</option></select></label>
    <fieldset data-connected><label>Source site<select name="selection">@foreach($connected as $key=>$label)<option value="{{ $key }}">{{ $label }}</option>@endforeach</select></label></fieldset>
  @else<input type="hidden" name="mode" value="account">@endif
  <fieldset data-account @if($connected) disabled hidden @endif>
    <label>Original site domain<input name="source" value="{{ old('source') }}" placeholder="www.example.org" required></label>
    <div class="transfer-cols"><label>SSH hostname<input name="host" value="{{ old('host') }}" placeholder="host.example.org" required></label><label>SSH port<input type="number" name="port" value="{{ old('port',22) }}" min="1" max="65535" required></label></div>
    <label>cPanel SSH username<input name="user" value="{{ old('user') }}" autocomplete="off" required></label>
    <label>Server SSH fingerprint<input name="fingerprint" value="{{ old('fingerprint') }}" placeholder="SHA256:…" required></label>
    <p class="hint">Use the SSH host fingerprint supplied by the hosting provider.</p>
    <label>SSH password<input type="password" name="password" autocomplete="new-password"></label>
    <label>Or upload an unencrypted SSH private key<input type="file" name="key"></label>
  </fieldset>
@endif
<label>Private destination hostname (optional)<input name="destination" value="{{ old('destination') }}" placeholder="Generate a private hostname"></label>
<p class="hint">{{ $panelBrand->shortName }} creates a fresh private hostname unless you enter one. Public DNS is managed separately.</p>
<details class="fold" data-source-options><summary><x-icon name="database"/>Source directory and database <x-icon name="down"/></summary><div class="fold-body">
  @if($mode==='backup')<label>Original domain, if missing from the backup<input name="source" value="{{ old('source') }}"></label>@endif
  <label>Document root<input name="documentRoot" value="{{ old('documentRoot','public_html') }}"></label>
  <label>Database name<input name="database" value="{{ old('database') }}" placeholder="Detected for WordPress"></label>
  <label class="check"><input type="checkbox" name="filesOnly" value="1"> This site uses no database</label>
</div></details>
<button class="primary" type="submit"><x-icon :name="$mode==='backup' ? 'upload' : 'migrate'"/>{{ $mode==='backup' ? 'Upload and restore' : 'Start private transfer' }}</button>
@if($mode==='backup')<noscript><p>Enable JavaScript for the chunked backup upload.</p></noscript><progress data-upload-progress hidden></progress><p role="status" aria-live="polite" data-upload-status></p>@endif
</form></div></div>
@endsection
