<section class="card padded site-launch" id="site-launch">
  @if(!$launch)
    <h2>Automatic HTTPS</h2>
    <p>Keep this site private until a release is ready and DNS proves you control every domain. The server will request a certificate, publish the site and redirect aliases to <strong>{{ $domain }}</strong>.</p>
    <form method="post" action="{{ route('sites.launch', $domain) }}">
      @csrf
      <input type="hidden" name="operation" value="start">
      <input type="hidden" name="release" value="{{ $state['active'] ?? '' }}">
      <label for="confirm-launch">Enter {{ $domain }} to authorize publication</label>
      <div class="launch-line">
        <input id="confirm-launch" name="confirmation" autocomplete="off" spellcheck="false" required>
        <button class="primary">Set up HTTPS</button>
      </div>
    </form>
  @else
    @php
      $phase = $launch->status;
      $label = match ($phase) {
          'waiting_release' => 'Waiting for a release',
          'queued' => 'Check queued',
          'checking' => 'Checking DNS',
          'waiting_dns' => 'Waiting for DNS',
          'issuing' => 'Requesting certificate',
          'staged' => 'Testing public HTTPS',
          'failed' => 'Setup paused',
          'live' => 'Setup complete',
      };
    @endphp
    <div class="launch-line">
      <h2>Automatic HTTPS</h2>
      <strong class="pill">{{ $label }}</strong>
      @if($phase !== 'live')<a href="{{ route('sites.show', $domain) }}#site-launch">Refresh status</a>@endif
    </div>
    @if($phase === 'live')
      <p>HTTPS verified for {{ implode(', ', [$domain, ...$launch->aliases]) }} on {{ $launch->updated_at->toFormattedDateString() }}. You can remove the verification TXT records.</p>
      <a href="https://{{ $domain }}/" target="_blank" rel="noopener noreferrer">Open {{ $domain }} ↗</a>
    @else
      @if($launch->message)<p role="status">{{ $launch->message }}</p>@endif
      @if(in_array($phase, ['waiting_release', 'queued', 'checking', 'waiting_dns', 'failed']))
        @if($phase === 'waiting_release')
          <p><a href="{{ route('sites.show', [$domain, 'tab' => 'deployments']) }}">Deploy a release</a> with a working homepage. DNS checks begin when a release is active.</p>
        @endif
        <p>Point each name to {{ $launch->node }} at your DNS provider. Remove conflicting IPv4 and IPv6 records. Add one TXT record for each name to prove ownership.</p>
        <dl class="launch-records">
          @foreach([$domain, ...$launch->aliases] as $name)
            @foreach($launch->addresses as $address)
              <dt>{{ str_contains($address, ':') ? 'AAAA' : 'A' }} · {{ $name }}</dt>
              <dd><code>{{ $address }}</code><button type="button" data-copy-record aria-label="Copy address for {{ $name }}">Copy</button></dd>
            @endforeach
            <dt>TXT · _pcp-verify.{{ $name }}</dt>
            <dd><code>pcp-verification={{ $launch->token }}</code><button type="button" data-copy-record aria-label="Copy TXT value for {{ $name }}">Copy</button></dd>
          @endforeach
        </dl>
        <p class="hint">Use full names unless your provider appends the zone. Both public resolvers must agree. @if($phase !== 'failed')DNS checks repeat automatically. @endif Aliases redirect to {{ $domain }}.</p>
        @if($phase !== 'checking')
          <form method="post" class="launch-line" action="{{ route('sites.launch', $domain) }}">
            @csrf
            <input type="hidden" name="id" value="{{ $launch->id }}">
            <input type="hidden" name="release" value="{{ $state['active'] ?? '' }}">
            <button class="primary" name="operation" value="retry">{{ $phase === 'failed' || ($launch->release && $launch->release !== ($state['active'] ?? null)) ? 'Retry with current release' : 'Check again' }}</button>
            <button name="operation" value="cancel">Cancel setup</button>
          </form>
        @endif
      @else
        <p>DNS verified. The server is checking the certificate, homepage and alias redirects before it confirms publication.</p>
      @endif
    @endif
  @endif
</section>
