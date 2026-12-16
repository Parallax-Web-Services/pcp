@php($dnsReview = \App\Services\DnsReview::present($row))
<div class="dns-finding">
  <span class="dns-state dns-{{ $dnsReview['state'] }}"><x-icon name="globe"/>{{ $dnsReview['label'] }}</span>
  @isset($row['dns'])
    <time class="dns-time" datetime="{{ $row['dns']['checkedAt'] }}" title="{{ \Carbon\CarbonImmutable::parse($row['dns']['checkedAt'])->utc()->format('M j, Y H:i:s') }} UTC">Checked {{ \Carbon\CarbonImmutable::parse($row['dns']['checkedAt'])->utc()->format('M j, H:i') }} UTC</time>
  @endisset
</div>
@if($dnsReview['addresses'])
  <ul class="dns-values dns-addresses" aria-label="Public web addresses">@foreach($dnsReview['addresses'] as $address)<li>{{ $address }}</li>@endforeach</ul>
@endif
@if($dnsReview['summary'])<p class="dns-explanation">{{ $dnsReview['summary'] }}</p>@endif
@if($dnsReview['aliases'])
  <ul class="alias-findings" aria-label="Aliases with different routing">@foreach($dnsReview['aliases'] as $alias=>$label)<li><x-icon name="link"/><b>{{ $alias }}</b><span>{{ $label }}</span></li>@endforeach</ul>
@endif
@foreach($dnsReview['zones'] as $zone)
  <section class="dns-zone" aria-label="Nameservers for {{ $zone['zone'] }}">
    <x-icon name="server"/>
    <div><h4>Nameservers for {{ $zone['zone'] }}</h4>
      <p>@if($zone['parent'])Delegated by {{ str_contains($zone['parent'], '.') ? $zone['parent'] : '.'.$zone['parent'] }}@else Reported by {{ implode(' and ', $zone['resolvers']) }}@endif</p>
      <ul class="dns-values">@foreach($zone['servers'] as $server)<li>{{ $server }}</li>@endforeach</ul>
    </div>
  </section>
@endforeach
@if($dnsReview['details'])
  <details data-dns-details class="fold dns-details"><summary><x-icon name="list"/>DNS details <x-icon name="down"/></summary>
    <div class="dns-records">
      @foreach($dnsReview['details'] as $group)
        <section class="dns-hosts">
          <h4>{{ implode(' · ', $group['names']) }}</h4>
          @forelse($group['providers'] as $provider)
            <div class="dns-provider"><h5>{{ implode(' and ', $provider['names']) }}</h5>
              <dl>@foreach($provider['rows'] as $record)
                <div><dt>{{ implode(' / ', $record['types']) }}</dt><dd>
                  @if($record['code'] !== 'NOERROR'){{ $record['code'] }}
                  @elseif(!$record['values'] && !$record['chain'])No record
                  @else
                    @if($record['chain'])<span>CNAME {{ implode(' → ', $record['chain']) }}</span>@endif
                    @foreach($record['values'] as $value)<span>{{ $value }}</span>@endforeach
                  @endif
                  @isset($record['ttl'])<small>TTL {{ $record['ttl'] }}s</small>@endisset
                </dd></div>
              @endforeach</dl>
            </div>
          @empty <p class="hint">{{ str_starts_with($group['names'][0], '*.') ? 'A wildcard needs a specific hostname to check.' : 'No resolver observations yet.' }}</p>
          @endforelse
        </section>
      @endforeach
    </div>
  </details>
@endif
