@if(count($jobs))
<section class="card transfer-card" id="transfer-jobs"><h2>Transfer activity</h2>
  <ul class="job-list">@foreach($jobs as $job)<li><a href="{{ route('transfers.show',$job['id']) }}"><x-icon :name="$job['mode']==='archive' ? 'archive' : 'migrate'"/><strong>{{ $job['destination'] }}</strong><span>{{ ucfirst($job['phase']) }}</span><x-icon name="right"/></a></li>@endforeach</ul>
</section>
@endif
