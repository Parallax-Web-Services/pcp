@extends('hedwig.layout')
@section('mail')
<script defer src="{{ asset('hedwig.js') }}"></script>
<a class="back" href="{{ route('hedwig.domains.index') }}">← All sender domains</a>
<section class="hw-line hw-domain-head">
  <div>
    <h2>{{ $sender->domain }}</h2>
    <p>DNS checked {{ gmdate('M j, H:i:s', $records['time']) }} UTC</p>
  </div>
  <div class="hw-line">
    <form method="post" action="{{ route('hedwig.search') }}">@csrf<input type="hidden" name="query" value="{{ $sender->domain }}"><button>Message log</button></form>
    <form method="post" action="{{ route('hedwig.domains.refresh', $sender->id) }}">@csrf<button class="primary"><x-icon name="refresh"/> Recheck DNS</button></form>
  </div>
</section>
<div class="hw-instructions">
  @if($records['zone'])
    Open the <strong>{{ $records['zone'] }}</strong> zone in your DNS provider. Use the short host name if the provider appends the zone automatically. Use the full name otherwise.
  @else
    The DNS zone could not be detected. Use the full names below and omit any suffix your provider adds automatically.
  @endif
  Set TTL to <strong>3600 seconds</strong> for new records. Leave MX records unchanged.
</div>
<div class="hw-copy-status" role="status" aria-live="polite"></div>
@foreach(array_slice($records['checks'], 2) as $row)
  <section class="card hw-box hw-record">
    <div class="hw-line">
      <h3>{{ $row['label'] }} <span>· {{ ['SPF' => 'Sending servers', 'DKIM' => 'Message signature', 'DMARC' => 'Domain policy'][$row['label']] }}</span></h3>
      <span class="pill {{ in_array($row['result'], ['Matched','Published']) ? 'live' : '' }}">{{ $row['result'] }}</span>
    </div>
    <p>{{ $row['instruction'] }}</p>
    @if($row['alias'])
      <p class="hw-warn">This name resolves through a CNAME to {{ $row['alias'] }}. If a wildcard supplies it, leave the wildcard and add this exact TXT name. If the CNAME is explicit, resolve the conflict before adding TXT.</p>
    @endif
    <dl class="hw-fields">
      <div><dt>Type</dt><dd>TXT</dd></div>
      <div><dt>{{ $records['zone'] ? 'Host / Name' : 'Full name' }}</dt>
        <dd><code>{{ $row['relative'] }}</code><button type="button" data-copy hidden aria-label="Copy {{ $row['label'] }} host">Copy</button></dd>
      </div>
      @if($records['zone'])
        <div><dt>Full name</dt><dd><code>{{ $row['name'] }}</code><button type="button" data-copy hidden aria-label="Copy {{ $row['label'] }} full name">Copy</button></dd></div>
      @endif
      @if($row['value'])
        <div class="hw-value"><dt>TXT value</dt><dd><code>{{ $row['value'] }}</code><button type="button" data-copy hidden aria-label="Copy {{ $row['label'] }} value">Copy</button></dd></div>
      @endif
    </dl>
    @if($row['label'] === 'DKIM')
      @if($row['value'])
        <details><summary>For DNS editors that require quoted segments</summary>
          <p>Use these adjacent quoted strings in one TXT record only if your editor requires them.</p>
          <div class="hw-segments"><code>{{ '"'.implode('" "', str_split($row['value'], 240)).'"' }}</code><button type="button" data-copy hidden>Copy</button></div>
        </details>
      @endif
      <details @if($row['result'] === 'Conflict') open @endif><summary>Change DKIM selector</summary>
        <form class="hw-selector" method="post" action="{{ route('hedwig.domains.selector', $sender->id) }}">
          @csrf
          <label>Selector <input name="selector" value="{{ $sender->selector }}" required maxlength="63" spellcheck="false"></label>
          <button>Update selector</button>
        </form>
        <p>This changes the DNS name for the same key. Coordinate any change with the mail signer.</p>
      </details>
    @endif
  </section>
@endforeach
<p>DNS checks confirm the records {{ $panelBrand->shortName }} can see. Verify a signed delivery before enabling a sender. HEDWIG manages its own mail server A and PTR records separately.</p>
@endsection
