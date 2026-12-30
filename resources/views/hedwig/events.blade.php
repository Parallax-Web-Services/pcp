@extends('hedwig.layout')
@section('mail')
<section class="card">
  <div class="toolbar"><h2>Message log</h2><span>{{ number_format($events->total()) }} events · UTC</span>
    @if($events->total())<a class="button" href="{{ route('hedwig.export', ['kind' => $filter, 'period' => $period, 'lookup' => $lookup]) }}"><x-icon name="download"/> Export CSV</a>@endif</div>
  <div class="hw-filters">
    <form method="post" action="{{ route('hedwig.search') }}">
      @csrf
      <label for="query">Queue ID, Message-ID, email address or domain</label>
      <div><input type="search" id="query" name="query" placeholder="Exact match" maxlength="254" autocomplete="off" required><button class="primary">Search</button></div>
    </form>
    <form action="{{ route('hedwig.events') }}" method="get">
      @if($lookup)<input type="hidden" name="lookup" value="{{ $lookup }}">@endif
      <label>Event
        <select name="kind">
          <option value="">All events</option>
          @foreach(\App\Services\HedwigStatus::KINDS as $kind => $name)
            <option value="{{ $kind }}" @selected($kind === $filter)>{{ $name }}</option>
          @endforeach
        </select>
      </label>
      <label>Period
        <select name="period">
          @foreach([1 => '1 hour', 24 => '24 hours', 168 => '7 days', 720 => '30 days'] as $hours => $name)
            <option value="{{ $hours }}" @selected((string) $hours === $period)>{{ $name }}</option>
          @endforeach
        </select>
      </label>
      <button>Apply</button>
    </form>
  </div>
  <div class="hw-meta">
    <span>{{ $lookup ? 'Showing queues matching your search.' : 'Addresses are masked. Select a queue ID for the complete timeline.' }}</span>
    @if($lookup || $filter || $period !== '720')<a href="{{ route('hedwig.events') }}">Clear filters</a>@endif
  </div>
  @include('hedwig.rows')
  @if($events->hasPages())
    <nav class="hw-meta" aria-label="Event pages">
      @if($events->previousPageUrl())<a href="{{ $events->previousPageUrl() }}">← Previous</a>@endif
      <span>Page {{ $events->currentPage() }} of {{ $events->lastPage() }}</span>
      @if($events->nextPageUrl())<a href="{{ $events->nextPageUrl() }}">Next →</a>@endif
    </nav>
  @endif
</section>
@endsection
