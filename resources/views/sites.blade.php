@extends('layout')
@section('title', 'Sites · Parallax CP')
@section('body')
<div class="heading">
  <h1>Sites <small>{{ $total }}</small></h1>
  <div class="site-tools">
    <form class="search" method="get">
      <input type="search" name="q" value="{{ $query }}" aria-label="Filter by domain" placeholder="Filter by domain">
      <button>Search</button>
    </form>
    <a class="button primary" href="{{ route('imports.index') }}">Import sites</a>
  </div>
</div>
<section class="card" aria-label="Site directory">
  @if($rows)
    <div class="scroll"><table>
      <thead><tr><th>Domain</th><th>Source</th><th>Runtime</th><th>Hosting status</th><th>Current release</th></tr></thead>
      <tbody>
      @foreach($rows as $row)
        <tr>
          <td><a class="domain" href="{{ route('sites.show', $row['domain']) }}">{{ $row['domain'] }}</a></td>
          <td>{{ $row['source'] }}</td>
          <td>{{ $row['state'] ? 'PHP '.$row['state']['php'] : ($row['php'] ? $row['php'].' requested' : 'Unspecified') }}</td>
          <td>@include('status', ['state' => $row['state']])</td>
          <td class="mono">{{ substr($row['state']['active'] ?? '—', 0, 12) }}</td>
        </tr>
      @endforeach
      </tbody>
    </table></div>
  @elseif($query !== '')
    <p class="empty">No domains match “{{ $query }}”. <a href="{{ route('sites.index') }}">Show all sites</a></p>
  @else
    <div class="empty"><h2>Add your first site</h2><a href="{{ route('imports.index') }}">Choose an inventory</a></div>
  @endif
</section>
@endsection
