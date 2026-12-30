@extends('hedwig.layout')
@section('mail')
<a href="{{ route('hedwig.events') }}" class="back">← Message log</a>
<section class="card hw-box">
  <div class="hw-line"><h2>Queue <span class="mono">{{ $queue }}</span></h2><span>{{ config('hedwig.host') }} · UTC</span></div>
  <ol class="hw-timeline">
    @foreach($events as $event)
      <li>
        <time>{{ gmdate('M j, Y H:i:s', intdiv($event->at, 1000000)) }}.{{ sprintf('%03d', intdiv($event->at % 1000000, 1000)) }}</time>
        <div>
          <h3 class="hw-{{ $event->kind }}">{{ \App\Services\HedwigStatus::KINDS[$event->kind] }}</h3>
          @if($event->message)<p>Message-ID &lt;{{ $event->message }}&gt;</p>@endif
          @if($event->sender_domain || $event->recipient_domain)@include('hedwig.envelope')@endif
          @if($event->relay)<p>Relay {{ $event->relay }}</p>@endif
          @if($event->code || $event->dsn)<p>SMTP {{ $event->code }} {{ $event->dsn }}</p>@endif
          @if($event->reason)<p>{{ \App\Services\HedwigStatus::REASONS[$event->reason] }}</p>@endif
          @if(isset($event->delay_ms))<p>Delay {{ $event->delay_ms / 1000 }}s</p>@endif
          @if(isset($event->size))<p>{{ number_format($event->size) }} bytes</p>@endif
        </div>
      </li>
    @endforeach
  </ol>
  <p>Remote acceptance means the next server accepted the message. Removal closes the local queue entry.</p>
</section>
@endsection
