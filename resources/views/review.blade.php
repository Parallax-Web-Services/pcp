@extends('layout')
@section('title', 'Review inventory · Parallax CP')
@section('body')
<a class="back" href="{{ route('imports.index') }}">← Parachute imports</a>
<div class="heading">
  <div><p class="eyebrow">{{ $batch->document['source'] }} → Parallax CP</p><h1>Review inventory</h1></div>
  <a class="button" href="{{ route('imports.download', $batch) }}">Download manifest</a>
</div>
@if($batch->document['additionalPagesAdvertised'])<p class="notice">The source advertises another page. This inventory covers only the records in this file.</p>@endif
@if($batch->document['inventoryType'] === 'sample')<p class="notice">This manifest contains a sample inventory.</p>@endif
<section class="card">
  <div class="toolbar">
    <h2>{{ count($batch->document['sites']) }} {{ count($batch->document['sites']) === 1 ? 'site' : 'sites' }}</h2>
    @if($batch->applied_at)
      <a class="button" href="{{ route('sites.index') }}">View site directory</a>
    @else
      <form method="post" action="{{ route('imports.apply', $batch) }}">@csrf <button class="primary">Add to site directory</button></form>
    @endif
  </div>
  <div class="scroll"><table>
    <thead><tr><th>Domain</th><th>Aliases</th><th>Requested PHP</th><th>Migration</th></tr></thead>
    <tbody>
    @foreach($batch->document['sites'] as $row)
      <tr>
        <td>@if($batch->applied_at && !$deleted->containsStrict($row['domain']))<a class="domain" href="{{ route('sites.show', $row['domain']) }}">{{ $row['domain'] }}</a>@else<strong>{{ $row['domain'] }}</strong>@endif</td>
        <td>{{ implode(', ', $row['aliases']) ?: '—' }}</td><td>{{ $row['phpVersion'] ?: 'Unspecified' }}</td>
        <td><a href="{{ route('imports.checklist', [$batch, $row['domain']]) }}">Site checklist</a></td>
      </tr>
    @endforeach
    </tbody>
  </table></div>
  <p class="foot">{{ $batch->applied_at ? 'Added to the directory '.$batch->applied_at->format('M j, Y H:i').' UTC.' : 'Adding sites records their requested settings. You prepare hosting separately on each site.' }}</p>
</section>
@endsection
