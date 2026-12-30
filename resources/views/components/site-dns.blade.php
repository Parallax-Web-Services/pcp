@props(['domain', 'site' => null, 'compact' => false])
@if(\App\Services\SiteDns::publicName($domain))
  <div class="web-dns {{ $compact ? 'dns-compact' : 'dns-full' }}" data-dns-url="{{ route('sites.dns', $site && $site !== $domain ? [$site, 'hostname' => $domain] : $domain) }}">
    <div class="dns-line">
      <span data-dns-state="checking" role="status">Checking…</span>
      <button type="button" data-recheck aria-label="Recheck DNS for {{ $domain }}" title="Recheck DNS and HTTPS" hidden>
        <x-icon name="refresh"/> {{ $compact ? '' : 'Recheck' }}
      </button>
    </div>
    <div data-dns-addresses class="mono"></div>
    @unless($compact)
      <div data-destination></div>
      <div data-dns-records></div>
      <p class="hint" data-dns-time></p>
    @endunless
    <noscript>Enable JavaScript to check public DNS.</noscript>
  </div>
@else
  <span class="muted">Private name</span>
@endif
