@extends('layout')
@section('title', 'MCP approvals')
@section('body')
@include('mcp.tabs')
<p class="muted">Requests expire after 15 minutes. Review the hosting record and exact change. Approval sends the action to the host immediately.</p>
@forelse($requests as $item)
  @php($details = json_decode($item->arguments, true))
  @php($state = $item->state === 'pending' && $item->expires_at <= now()->toDateTimeString() ? 'expired' : $item->state)
  <section class="card padded mcp-review">
    <div class="destination-heading"><h2>{{ \App\Models\McpToken::ACTIONS[$item->tool] }}</h2><span class="pill">{{ ucfirst($state) }}</span></div>
    <p class="muted">#{{ substr($item->id, 0, 8) }} · {{ $item->username }} · Token #{{ $item->token_id }} · {{ $item->created_at }} UTC</p>
    <dl class="facts">
      <dt>Hosting record</dt><dd>{{ $item->site }}</dd>
      <dt>Primary</dt><dd>{{ $details['primary'] }}</dd>
      @if($details['active'])<dt>Active release</dt><dd class="mono">{{ $details['active'] }}</dd>@endif
      @foreach($details['inputs'] as $key => $value)
        <dt>{{ ucfirst($key) }}</dt><dd><strong>{{ $value }}</strong></dd>
      @endforeach
    </dl>
    @if($state === 'pending')
      <form action="{{ route('mcp.review', $item->id) }}" method="post">
        @csrf
        <label for="confirm-{{ $item->id }}">Type {{ $item->domain }} to approve before {{ $item->expires_at }} UTC</label>
        <div class="site-tools">
          <input id="confirm-{{ $item->id }}" name="confirmation" maxlength="253" autocomplete="off" spellcheck="false">
          <button class="primary" name="decision" value="approve">Approve and run</button>
          <button name="decision" value="reject">Reject</button>
        </div>
      </form>
    @elseif(in_array($state, ['running','unconfirmed']))
      <p class="hint">Check host state before requesting another change. This action will not be retried automatically.</p>
    @endif
  </section>
@empty
  <section class="card empty">No requests yet. Only operator connections with action permissions can submit changes.</section>
@endforelse
@include('mcp.pager', ['items' => $requests])
@endsection
