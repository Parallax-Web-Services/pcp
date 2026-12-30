@extends('layout')
@section('title', 'MCP plans and usage')
@section('body')
@include('mcp.tabs')
<section class="card directory mcp-table">
  <div class="toolbar"><h2>Account allowances</h2><span class="muted">{{ now('UTC')->format('F Y') }} · UTC</span></div>
  <div class="scroll"><table>
    <thead><tr><th>Account</th><th>Plan</th><th>Calls</th><th>Tokens</th><th>Valid through</th><th>Access</th></tr></thead>
    <tbody>
      @foreach($accounts as $account)
        @php($plan = $plans->get($account->id))
        <tr>
          <td data-label="Account">{{ $account->username }}</td>
          <td data-label="Plan">{{ $plan->name ?? 'Self-hosted' }}</td>
          <td data-label="Calls">{{ $usage[$account->id] ?? 0 }} / {{ $plan->monthly_calls ?? '∞' }}</td>
          <td data-label="Tokens">{{ $counts[$account->id] ?? 0 }} / {{ $plan->max_tokens ?? '∞' }}</td>
          <td data-label="Valid through">{{ $plan?->expires_at ? substr($plan->expires_at, 0, 10) : 'No expiry' }}</td>
          <td>
            <details>
              <summary>Manage</summary>
              <form method="post" action="{{ route('mcp.plans.save', $account) }}" class="mcp-plan">
                @csrf @method('PUT')
                <label>Plan name<input type="text" name="name" required maxlength="80" value="{{ $plan->name ?? 'Self-hosted' }}"></label>
                <label>Monthly calls<input name="monthly_calls" type="number" min="0" max="100000000" value="{{ $plan->monthly_calls ?? '' }}" placeholder="Unlimited"></label>
                <label>Unexpired tokens<input name="max_tokens" type="number" min="0" max="10000" value="{{ $plan->max_tokens ?? '' }}" placeholder="Unlimited"></label>
                <label>Valid through<input name="expires_at" type="date" value="{{ substr($plan->expires_at ?? '', 0, 10) }}"></label>
                <button>Save plan</button>
              </form>
            </details>
          </td>
        </tr>
      @endforeach
    </tbody>
  </table></div>
  @include('mcp.pager', ['items' => $accounts])
  <p class="foot">Leave limits or expiry blank for unrestricted access. Each allowed tool invocation counts once, including failed checks. Denied calls are excluded. Token limits apply when issuing new credentials. Plan changes never charge a customer.</p>
</section>
@endsection
