@props(['domain', 'compact' => false])
@if(\App\Services\SiteDns::publicName($domain))
  <a class="{{ $compact ? 'external-site' : 'button' }}" href="https://{{ $domain }}/" target="_blank" rel="noopener noreferrer"
     aria-label="View site at {{ $domain }} in a new tab" title="Open the public HTTPS address in a new tab">
    {{ $compact ? '' : 'View site' }} <x-icon name="external"/>
  </a>
@endif
