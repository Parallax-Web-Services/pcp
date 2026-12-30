@extends('layout')
@section('title','Transfer status')
@section('body')
<div class="transfer-shell"><a class="back icon-link" href="{{ route('imports.index') }}"><x-icon name="left"/> Parachute imports</a><header class="review-heading"><div><p class="eyebrow"><x-icon :name="$job['mode']==='archive' ? 'archive':'migrate'"/> {{ $job['mode']==='archive' ? 'Offline archive':'Private transfer' }}</p><h1>{{ $job['destination'] }}</h1></div></header>
<section class="card transfer-card" data-transfer-status data-url="{{ route('transfers.show',$job['id']) }}" data-phase="{{ $job['phase'] }}">
  <h2 data-phase>{{ ucfirst($job['phase']) }}</h2><p role="status" aria-live="polite" data-job-message>{{ $job['message'] }}</p>
  @if($job['phase']==='succeeded' && $job['mode']!=='archive' && $deleted)<p class="hint">This site has been deleted from {{ $panelBrand->shortName }}.</p>
  @elseif($job['phase']==='succeeded' && $job['mode']!=='archive')<a class="button primary" href="{{ route('sites.show',$job['destination']) }}"><x-icon name="globe"/>Open site in {{ $panelBrand->shortName }}</a>
  @elseif($job['phase']==='succeeded')<p>Archive SHA-256 <code>{{ $job['receipt']['sha256'] }}</code></p><p class="hint">{{ $job['receipt']['path'] }}</p>
  @elseif($job['phase']==='failed')
    @if($job['retryable'] ?? false)<form method="post" action="{{ route('transfers.retry',$job['id']) }}">@csrf<button class="primary"><x-icon name="refresh"/>Resume captured transfer</button></form>@endif
    <a class="button" href="{{ isset($job['batch']) ? route('imports.show',$job['batch']) : route('transfers.create',['from'=>$job['mode']==='backup'?'backup':'live']) }}">Return to transfer</a>
  @else<p class="hint">This page updates automatically. Transfers continue after you close this tab once the input is queued.</p>@endif
</section></div>
@endsection
