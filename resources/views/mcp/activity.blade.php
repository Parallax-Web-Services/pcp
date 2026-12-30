@extends('layout')
@section('title', 'MCP activity')
@section('body')
@include('mcp.tabs')
<section class="card directory mcp-table">
  <div class="toolbar"><h2>Activity</h2>
    @if(request('token'))<a href="{{ route('mcp.activity') }}">All connections</a>@endif
  </div>
  @if($events->count())
  <div class="scroll"><table>
    <thead><tr><th>Time (UTC)</th><th>Account</th><th>Event</th><th>Target</th><th>Result</th></tr></thead>
    <tbody>
      @foreach($events as $event)
        <tr>
          <td data-label="Time (UTC)">{{ $event->created_at }}</td>
          <td data-label="Account">{{ $event->username }} @if($event->token_id)<a href="{{ route('mcp.activity', ['token' => $event->token_id]) }}">#{{ $event->token_id }}</a>@endif</td>
          <td data-label="Event">{{ $event->event }} @if($event->request_id)<small class="muted">#{{ substr($event->request_id, 0, 8) }}</small>@endif</td>
          <td data-label="Target">{{ $event->target ?? '—' }}</td>
          <td data-label="Result"><span class="pill {{ in_array($event->result, ['succeeded','confirmed']) ? 'live' : '' }}">{{ ucfirst($event->result) }}</span></td>
        </tr>
      @endforeach
    </tbody>
  </table></div>
  @include('mcp.pager', ['items' => $events])
  @else
    <p class="empty">Token changes and tool calls will appear here.</p>
  @endif
  <p class="foot">Activity includes authenticated attempts. Tokens, tool arguments and response bodies stay out of this history.</p>
</section>
@endsection
