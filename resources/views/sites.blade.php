@extends('layout')
@section('title', 'Sites')
@section('body')
<div class="heading sites-heading">
  <h1>{{ auth()->user()->is_staff ? 'Sites' : 'My sites' }} <small>{{ $total }}</small></h1>
  <div class="site-tools">
    @if(auth()->user()->is_staff)
      <a class="button" href="{{ route('imports.index') }}"><x-icon name="migrate"/> Import sites</a>
      <a class="button primary" href="{{ route('sites.create') }}"><span aria-hidden="true">+</span> Add site</a>
    @endif
  </div>
</div>
@if($hostError)<p class="notice error" role="alert">{{ $hostError }}</p>@endif
<section class="card directory site-directory" aria-label="Site directory">
  <div class="toolbar">
    <form class="search" method="get">
      <input type="search" name="q" value="{{ $query }}" aria-label="Filter by domain" placeholder="Filter by domain">
      <button>Search</button>
    </form>
    @if(auth()->user()->is_staff)
      <a class="archive-link" href="{{ route('sites.archived') }}"><x-icon name="archive"/> Archived ({{ $archiveCount }})</a>
    @endif
  </div>
  @if($rows || $drafts->isNotEmpty())
    <div class="scroll"><table>
      <thead><tr><th scope="col">Domain</th><th scope="col">Destination</th><th scope="col">Source</th><th scope="col">Runtime</th><th scope="col">Local status</th>@unless($nativeMode)<th scope="col">Release</th>@endunless</tr></thead>
      <tbody>
      @foreach($rows as $row)
        <tr>
          <td><div class="site-domain"><a class="domain" href="{{ route('sites.show', $row['names']['primary']) }}">{{ $row['names']['primary'] }}</a>
            <x-public-site :domain="$row['names']['primary']" compact/>
          </div>
          @if(count($row['names']['indexDomains']) > 1)
            <a class="more-domains" href="{{ route('sites.show', [$row['names']['primary'], 'tab' => 'domains']) }}"
               title="{{ implode(', ', $row['names']['indexDomains']) }}">{{ count($row['names']['indexDomains']) }} domains</a>
          @endif
          @if($row['builder'])
            <a class="builder-edit" href="{{ route('infinity.studio', $row['builder']['slug']) }}">Edit in Infinity</a>
          @endif
          </td>
          <td data-label="Destination"><x-site-dns :domain="$row['names']['primary']" :site="$row['domain']" compact/></td>
          <td data-label="Source">{{ $row['source'] }}</td>
          <td data-label="Runtime">{{ $row['state'] ? 'PHP '.$row['state']['php'] : ($row['php'] ? $row['php'].' requested' : 'Unspecified') }}</td>
          <td data-label="Local status">
            @if($nativeMode)
              {{ $hostError ? 'Host service unavailable' : ($row['configured'] ? 'Route configured' : 'Awaiting route configuration') }}
            @else
              @include('status', ['state' => $row['state']])
            @endif
          </td>
          @unless($nativeMode)
            <td data-label="Current release" class="mono">
              @if($row['state']['active'] ?? false)
                <a href="{{ route('sites.show', [$row['names']['primary'], 'tab'=>'deployments']) }}">{{ substr($row['state']['active'], 0, 12) }}</a>
              @else — @endif
            </td>
          @endunless
        </tr>
      @endforeach
      @foreach($drafts as $draft)
        <tr>
          <td><a class="domain" href="{{ route('infinity.index') }}#site-{{ $draft['slug'] }}">{{ $draft['primary'] ?? $draft['name'] }}</a>
            @if(count($draft['indexDomains']) > 1)<small class="muted draft-names">{{ implode(', ', array_diff($draft['indexDomains'], [$draft['primary']])) }}</small>@endif
            <a class="external-site" href="{{ route('infinity.preview', $draft['slug']) }}" target="_blank" rel="noopener noreferrer" aria-label="Preview draft of {{ $draft['name'] }} in a new tab"><x-icon name="external"/></a>
            <a class="builder-edit" href="{{ route('infinity.studio', $draft['slug']) }}">Edit in Infinity</a>
          </td>
          <td data-label="Destination">—</td>
          <td data-label="Source">Infinity Builder · {{ app(\Parallax\Infinity\Edition::class)->name() }}</td>
          <td data-label="Runtime">—</td>
          <td data-label="Local status"><span class="pill">Builder only</span></td>
          @unless($nativeMode)<td data-label="Current release">—</td>@endunless
        </tr>
      @endforeach
      </tbody>
    </table></div>
  @elseif($query !== '')
    <p class="empty">No domains match “{{ $query }}”. <a href="{{ route('sites.index') }}">Show all sites</a></p>
  @elseif(!auth()->user()->is_staff)
    <div class="empty"><h2>No sites assigned</h2><p>Contact your hosting provider to request access.</p></div>
  @else
    <div class="empty"><h2>Add your first site</h2><a href="{{ route('sites.create') }}">Start with a domain</a> or <a href="{{ route('imports.index') }}">choose an inventory</a>.</div>
  @endif
</section>
@endsection
