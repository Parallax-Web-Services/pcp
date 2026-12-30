@extends('layout')
@section('title', 'Archived sites')
@section('body')
<a class="back" href="{{ route('sites.index') }}">← Sites</a>
<div class="heading">
  <h1>Archived sites <small>{{ $total }}</small></h1>
  <form class="search" method="get">
    <input type="search" name="q" value="{{ $query }}" aria-label="Filter archived domains" placeholder="Filter by domain">
    <button>Search</button>
  </form>
</div>
<section class="card directory" aria-label="Archived sites">
  @if($archives->isNotEmpty())
    <div class="scroll"><table>
      <thead><tr><th scope="col">Domain</th><th scope="col">Archived (UTC)</th><th scope="col">Operator</th><th scope="col">Actions</th></tr></thead>
      <tbody>
      @foreach($archives as $archive)
        <tr>
          <td><a class="domain" href="{{ route('sites.show', $archive->domain) }}">{{ $groups[$archive->domain]['primary'] }}</a></td>
          <td data-label="Archived (UTC)">{{ $archive->archived_at->utc()->format('M j, Y H:i') }}</td>
          <td data-label="Operator">{{ $archive->operator?->username ?? '—' }}</td>
          <td>
            <div class="site-tools">
              <form method="post" action="{{ route('sites.restore', [$archive->domain, $archive->id]) }}">
                @csrf <button aria-label="Restore {{ $archive->domain }}">Restore</button>
              </form>
              <a class="delete-link" href="{{ route('sites.show', $archive->domain) }}#delete" aria-label="Delete {{ $archive->domain }} from {{ $panelBrand->shortName }}">Delete…</a>
            </div>
          </td>
        </tr>
      @endforeach
      </tbody>
    </table></div>
    <p class="foot">Archiving pauses access to hosting controls. Websites and scheduled jobs keep running.</p>
  @elseif($query !== '')
    <p class="empty">No archived domains match “{{ $query }}”. <a href="{{ route('sites.archived') }}">Clear search</a></p>
  @else
    <div class="empty client-empty"><x-icon name="archive"/><h2>No archived sites</h2>
      <p>Open a site and choose Archive site to move it here.</p><a href="{{ route('sites.index') }}">View sites</a>
    </div>
  @endif
</section>
@endsection
