<section class="card padded site-resolution">
  <h2>Public destination</h2>
  <x-site-dns :domain="$names['primary']" :site="$domain"/>
  @if(\App\Services\SiteDns::publicName($names['primary']))
    @if(isset($tabs['settings']))
      <a href="{{ route('sites.show', [$names['primary'], 'tab' => 'settings']) }}">Edit expected destination</a>
    @endif
    <p class="hint">Checks cover public DNS and the first HTTPS response. A shared address or a proxy can hide which release handles traffic.</p>
  @endif
</section>
