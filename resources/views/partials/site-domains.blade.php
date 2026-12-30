<section class="card directory domain-list" aria-label="Site domains">
  <div class="toolbar">
    <h2>Domains <small>{{ count($names['indexDomains']) }}</small></h2>
    <span class="hint">Check each name separately, including www.</span>
  </div>
  <table>
    <thead><tr><th>Domain</th><th>Destination</th>@if(auth()->user()->is_staff)<th>Manage</th>@endif</tr></thead>
    <tbody>
      @foreach($names['domains'] as $hostname)
        @php($primary = $hostname === $names['primary'])
        <tr>
          <td>
            <div class="site-domain"><strong>{{ $hostname }}</strong><x-public-site :domain="$hostname" compact/></div>
            @if(\App\Services\SiteDns::publicName($hostname))
              <button type="button" data-dns-setup="{{ $hostname }}" aria-label="Set up DNS for {{ $hostname }}" aria-haspopup="dialog" hidden>Set up DNS</button>
            @endif
            @if($primary)<span class="pill prepared">Primary</span>@endif
            @if(! $primary && ! in_array($hostname, $names['indexDomains'], true))<small class="muted">Alias</small>@endif
            @if($hostname === $domain && count($names['domains']) > 1)<small class="muted">Hosting record</small>@endif
          </td>
          <td data-label="Destination"><x-site-dns :domain="$hostname" :site="$domain" compact/></td>
          @if(auth()->user()->is_staff)
            <td>
              <div class="domain-actions">
                @if(\App\Services\SiteDns::publicName($hostname))
                  <a href="{{ route('sites.show', [$names['primary'], 'tab' => 'settings', 'hostname' => $hostname]) }}" aria-label="Edit check for {{ $hostname }}">Edit check</a>
                @endif
                @if(! $primary && !str_contains($hostname, '*'))
                  <form method="post" action="{{ route('sites.domains', $domain) }}">
                    @csrf
                    <input type="hidden" name="hostname" value="{{ $hostname }}">
                    <button name="operation" value="primary" aria-label="Make {{ $hostname }} primary">Make primary</button>
                  </form>
                  @if($hostname !== $domain)
                    <details>
                      <summary>Remove</summary>
                      <form method="post" action="{{ route('sites.domains', $domain) }}">
                        @csrf
                        <input type="hidden" name="hostname" value="{{ $hostname }}">
                        <p class="hint">Remove {{ $hostname }} and its check from this site? DNS stays unchanged.</p>
                        <button name="operation" value="remove">Remove domain</button>
                      </form>
                    </details>
                  @endif
                @endif
              </div>
            </td>
          @endif
        </tr>
      @endforeach
    </tbody>
  </table>
  <p class="foot">The primary domain appears in Sites and opens from View site. Hosting actions and releases stay with {{ $domain }}.</p>
</section>
<dialog id="dns-setup" aria-labelledby="dns-host">
  <form method="dialog">
    <span class="eyebrow">Website DNS</span>
    <button>Close</button>
  </form>
  <h2 id="dns-host"></h2>
  <p class="hint">Confirm ownership and site readiness first. This guide makes no DNS changes.</p>
  <div data-dns-plan aria-live="polite"></div>
  <p class="hint">Keep MX, TXT and mail records intact. Check if mail uses this address.</p>
  <footer>
    <small class="muted" data-checked></small>
    <button type="button" class="primary" data-check-again><x-icon name="refresh"/> Recheck DNS and HTTPS</button>
  </footer>
</dialog>
@if(auth()->user()->is_staff)
  <section class="card padded domain-add">
    <h2>Add a domain</h2>
    <p class="hint">Want www too? Add it here first. All assigned clients will see the new name. DNS, certificates and web routing stay unchanged.</p>
    <form method="post" action="{{ route('sites.domains', $domain) }}">
      @csrf
      <label for="additional-hostname">Domain or subdomain</label>
      <div>
        <input type="text" id="additional-hostname" name="hostname" value="{{ old('hostname') }}" placeholder="www.example.org" maxlength="254" required autocomplete="off" spellcheck="false" autocapitalize="none">
        <button class="primary" name="operation" value="add">Add domain</button>
      </div>
    </form>
  </section>
@endif
