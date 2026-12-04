@extends('layout')
@section('title', $domain.' migration · Parallax CP')
@section('body')
<a class="back" href="{{ route('imports.show', $batch) }}">← Inventory review</a>
<div class="heading"><div><p class="eyebrow">{{ $batch->document['source'] }} → Parallax CP</p><h1 class="site-name">{{ $domain }}</h1></div></div>
<section class="card padded">
  <h2>Migration checklist</h2>
  <form method="post" action="{{ route('imports.checklist.save', [$batch, $domain]) }}">
    @csrf
    @foreach($checks as $check)
      <label class="check"><input type="checkbox" name="verified[]" value="{{ $check['id'] }}" @checked($check['verified'])><span>{{ $check['task'] }}</span></label>
    @endforeach
    <p class="hint">Saved checks travel with the downloaded Parachute manifest.</p><button class="primary">Save checklist</button>
  </form>
</section>
@endsection
