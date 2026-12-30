@if($events->isEmpty())
  <p class="hw-blank">No matching events in the log.</p>
@else
<div class="scroll">
<table>
  <thead><tr><th>Time · UTC</th><th>Queue ID</th><th>Event</th><th>Envelope</th><th>SMTP</th><th>Delay</th></tr></thead>
  <tbody>
    @foreach($events as $event)
      <tr>
        <td>{{ gmdate('M j, H:i:s', intdiv($event->at, 1000000)) }}</td>
        <td><a class="mono" href="{{ route('hedwig.message', $event->queue) }}">{{ $event->queue }}</a></td>
        <td class="hw-{{ $event->kind }}">{{ \App\Services\HedwigStatus::KINDS[$event->kind] }}</td>
        <td>@include('hedwig.envelope')</td>
        <td>{{ $event->code }} {{ $event->dsn ?? ($event->code ? '' : '—') }}</td>
        <td>{{ isset($event->delay_ms) ? ($event->delay_ms / 1000).'s' : '—' }}</td>
      </tr>
    @endforeach
  </tbody>
</table>
</div>
@endif
