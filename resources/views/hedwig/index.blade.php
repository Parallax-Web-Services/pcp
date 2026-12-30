@extends('hedwig.layout')
@section('mail')
@php
    [$label, $hint] = match ($sample['state']) {
        'running' => ['Relay running', 'Postfix responded to the queue check.'],
        'absent' => ['Relay not installed', 'Install and configure Postfix on the mail host before enabling delivery.'],
        'stopped' => ['Relay stopped', 'Check the Postfix service and its journal on the mail host.'],
        'stale' => ['Status out of date', 'The last check is over five minutes old. Check the collector schedule.'],
        'disconnected' => ['Awaiting first check', 'Run pcp:hedwig-sync on the control panel to connect the mail host.'],
        default => ['Relay unavailable', 'Check Postfix status and the collector’s queue permissions.'],
    };
    $queue = $sample['queue'] ?? null;
    $disk = $sample['disk'] ?? null;
    $peak = max(array_map('array_sum', $hours));
    $healthy = $sample['state'] === 'running';
@endphp
<section class="card hw-host">
  <div class="hw-line">
    <div><span class="pill {{ $healthy ? 'live' : '' }}">{{ $label }}</span>
      <h2>{{ config('hedwig.identity') }}</h2>
      <p>{{ $hint }}</p>
    </div>
    <div class="hw-stamp">
      <span>{{ config('hedwig.host') }} · {{ config('hedwig.address') }}</span>
      @if($sample['checked'])<time datetime="{{ gmdate('c', $sample['checked']) }}">Checked {{ gmdate('M j, H:i:s', $sample['checked']) }} UTC</time>@endif
      <a href="{{ route('hedwig.index') }}"><x-icon name="refresh"/> Reload status</a>
    </div>
  </div>
  <dl class="hw-metrics">
    <div><dt>In queue</dt><dd>{{ $queue ? number_format($queue['messages']) : '—' }}</dd></div>
    <div><dt>Deferred</dt><dd>{{ $queue ? number_format($queue['deferred']) : '—' }}</dd></div>
    <div><dt>Oldest message</dt><dd>{{ $queue && $queue['messages'] ? \Carbon\CarbonInterval::seconds($queue['oldest_seconds'])->cascade()->forHumans(['short' => true, 'parts' => 2]) : '—' }}</dd></div>
    <div><dt>{{ ($disk['spool'] ?? false) ? 'Spool disk' : 'Host disk' }}</dt>
      <dd>{{ $disk ? $disk['percent'].'%' : '—' }} @if($disk)<small>{{ round($disk['free']/1073741824) }} GiB free</small>@endif</dd>
      @if($disk)<meter min="0" max="100" high="85" optimum="0" value="{{ $disk['percent'] }}" aria-label="Disk usage"></meter>@endif
    </div>
  </dl>
</section>
<div class="hw-grid">
  <section class="card hw-box">
    <div class="hw-line"><h2>Delivery attempts</h2><span>24 hourly intervals · UTC</span></div>
    @if($healthy && !$sample['journal'])<p class="hw-warn">No recent journal entries were available. Confirm log access if mail is moving.</p>@endif
    @if(($sample['journal'] ?? false) && $sample['through'] < $sample['checked'])
      <p class="hw-warn">Import catching up · Events through {{ gmdate('M j, H:i:s', $sample['through']) }} UTC</p>
    @endif
    @if($peak)
      <div class="hw-totals">
        @foreach(['sent' => 'Remote accepted', 'deferred' => 'Deferred', 'bounced' => 'Bounced', 'rejected' => 'Rejected', 'expired' => 'Expired'] as $kind => $title)
          <a href="{{ route('hedwig.events', ['kind' => $kind, 'period' => 24]) }}" class="hw-{{ $kind }}">{{ $title }} <strong>{{ number_format(array_sum(array_column($hours, $kind))) }}</strong></a>
        @endforeach
      </div>
      <svg class="hw-chart" viewBox="0 0 600 150" role="img" aria-label="Hourly SMTP attempts by outcome, UTC">
        @foreach($hours as $hour => $counts)
          @php($y = 125)
          <g>
            <title>{{ gmdate('H:00', $hour*3600) }} UTC · {{ array_sum($counts) }} attempts</title>
            <rect x="{{ $loop->index*25 }}" y="0" width="18" height="125" fill="#242035"/>
            @foreach($counts as $kind => $count)
              @php($height = 125*$count/$peak)
              @php($y -= $height)
              <rect class="hw-{{ $kind }}" x="{{ $loop->parent->index*25 }}" y="{{ $y }}" width="18" height="{{ $height }}" fill="currentColor"/>
            @endforeach
            @if($loop->index%4===0)<text x="{{ $loop->index*25 }}" y="145" fill="#b9abc9" font-size="13">{{ gmdate('H:00', $hour*3600) }}</text>@endif
          </g>
        @endforeach
      </svg>
      <p>Remote acceptance records the next server’s response. Retries count as separate attempts.</p>
    @else
      <div class="hw-empty">
        <svg viewBox="0 0 88 56" width="88" height="56" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M23 14h49v32H23zM23 14l24 20 25-20M23 46l17-18m32 18L55 28"/><path d="M5 22h12M1 29h14M9 36h8" opacity=".6"/></svg>
        <h3>No delivery attempts recorded</h3>
        <p>{{ $healthy ? 'Check journal access if you expected traffic.' : 'Delivery activity will appear here once the relay reports SMTP events.' }}</p>
      </div>
    @endif
  </section>
  <section class="card hw-box">
    <div class="hw-line"><h2>Sender DNS</h2>
      <form method="post" action="{{ route('hedwig.dns') }}">@csrf<button><x-icon name="refresh"/> Recheck DNS</button></form>
    </div>
    <p><a href="{{ route('hedwig.domains.show', $records['id']) }}">{{ $records['domain'] }}</a> · {{ gmdate('H:i:s', $records['time']) }} UTC</p>
    <dl class="hw-dns">
    @foreach($records['checks'] as $row)
      <div><dt>{{ $row['label'] }}</dt><dd>{{ $row['name'] }}</dd><dd class="{{ in_array($row['result'], ['Published','Matched']) ? 'hw-sent' : 'hw-deferred' }}">{{ $row['result'] }}</dd></div>
    @endforeach
    </dl>
    <div class="hw-line"><a href="{{ route('hedwig.domains.show', $records['id']) }}">DNS instructions →</a>
      <a class="button" href="{{ route('hedwig.domains.index') }}">Add domain</a></div>
  </section>
</div>
<section class="card">
 <div class="toolbar"><h2>Latest events</h2><a href="{{ route('hedwig.events') }}">Full message log →</a></div>
 @include('hedwig.rows', ['events' => $recent])
</section>
@endsection
