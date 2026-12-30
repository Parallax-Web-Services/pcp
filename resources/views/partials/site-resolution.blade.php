<section class="card padded site-resolution">
  <h2>Public destination</h2>
  <x-site-dns :domain="$domain"/>
  @if(\App\Services\SiteDns::publicName($domain))
    @if(isset($tabs['settings']))
      <a href="{{ route('sites.show', [$domain, 'tab' => 'settings']) }}">Edit expected destination</a>
    @endif
    <p class="hint">Checks cover public DNS and the first HTTPS response. A shared address or a proxy can hide which release handles traffic.</p>
  @endif
</section>
