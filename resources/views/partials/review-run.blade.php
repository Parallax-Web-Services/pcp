@unless(config('pcp.native_socket'))
  @php($actionable = $counts->get('archive',0)+$counts->get('migrate',0))
  @if($actionable)
    <section class="card transfer-card review-run"><h2>Run saved choices</h2><p>{{ $counts->get('migrate',0) }} to migrate privately · {{ $counts->get('archive',0) }} to archive offline. Skipped and pending sites are left out.</p>
    @if($connected)
      <form method="post" action="{{ route('imports.run',$batch) }}">@csrf<input type="hidden" name="version" value="{{ \App\Services\TransferQueue::reviewVersion($batch) }}"><button class="primary"><x-icon name="migrate"/>Run saved choices</button></form>
    @else
      <p class="hint">A source connection covering these sites is required for unattended transfers.</p>
      <a class="icon-link" href="{{ route('transfers.create',['from'=>'live']) }}"><x-icon name="server"/>Transfer with account credentials</a>
    @endif</section>
  @endif
  @include('partials.transfer-jobs')
@endunless
