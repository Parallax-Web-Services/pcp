@extends('layout')
@section('title', 'MCP connections')
@section('body')
@include('mcp.tabs')
@if($plain)
  <section class="card padded client-secret" aria-labelledby="new-token">
    <h2 id="new-token">Copy your token now</h2>
    <p>This token appears only once. Save it in a password manager and keep it out of chat and source control.</p>
    <code id="mcp-token" tabindex="0">{{ $plain }}</code>
    <p><a class="button" href="{{ route('mcp.index') }}">Hide token</a></p>
  </section>
@endif
<div class="client-grid mcp-connect">
  <form class="card padded client-profile" method="post" action="{{ route('mcp.store') }}" aria-labelledby="create-token">
    @csrf
    <h2 id="create-token">New token</h2>
    <label for="name">Token name</label>
    <input id="name" name="name" required maxlength="80" autocomplete="off" placeholder="Codex on my laptop"
           value="{{ is_string(old('name')) ? old('name') : '' }}">
    <label for="days">Expires after (days)</label>
    <input id="days" name="days" type="number" required min="1" max="90" aria-describedby="days-help"
           value="{{ is_numeric(old('days')) ? old('days') : 30 }}">
    <p id="days-help" class="hint">Choose 1 to 90 days. You can revoke a token anytime.</p>
    <fieldset class="mcp-options">
      <legend>Tools</legend>
      @foreach(\App\Models\McpToken::READ + ($user->is_staff ? \App\Models\McpToken::GLOBAL : []) as $key => $label)
        <label><input type="checkbox" name="tools[]" value="{{ $key }}" @checked(in_array($key, (array) old('tools', [...array_keys(\App\Models\McpToken::READ), 'pcp_list_servers'])))> {{ $label }}</label>
      @endforeach
    </fieldset>
    <details class="mcp-access" @if(old('scope') === 'selected' || old('sites')) open @endif>
      <summary>Limit to selected sites</summary>
      <input type="hidden" name="scope" value="all">
      <p class="hint">By default this token follows account access, including future sites. Selecting any site excludes the server directory and fleet.</p>
      @if($sites === null)
        <p class="notice error">Hosting inventory unavailable. Try again to choose sites.</p>
      @elseif(!$sites)
        <p class="muted">No hosting sites assigned.</p>
      @else
        <div class="mcp-options client-options">
          @foreach($sites as $key => $site)
            <label><input type="checkbox" name="sites[]" value="{{ $key }}" @checked(in_array($key, (array) old('sites', [])))> {{ $site['primary'] }}</label>
          @endforeach
        </div>
      @endif
    </details>
    @if($actions)
      <details class="mcp-access">
        <summary>Request changes</summary>
        <p class="hint">An operator must approve each change in the panel. Requests expire after 15 minutes.</p>
        <div class="mcp-options">
          @foreach($actions as $key => $label)
            <label><input type="checkbox" name="tools[]" value="{{ $key }}"> {{ $label }}</label>
          @endforeach
        </div>
      </details>
    @endif
    <button class="primary">Create token</button>
  </form>
  <div>
  <section class="card padded mcp-intro">
    <h2>Connect to {{ $panelBrand->shortName }}</h2>
    <p>Enter this URL in an MCP client that supports OAuth. Sign in here and choose the sites and tools to share.</p>
    <code>{{ $endpoint }}</code>
    <p class="hint">For a personal token, use the form on this page. The token appears only once.</p>
  </section>
  <section class="card padded" aria-labelledby="codex-setup">
    <h2 id="codex-setup">Connect Codex</h2>
    <p class="muted">Set the <code>PCP_MCP_TOKEN</code> environment variable to your token on the device running Codex.</p>
    <label for="codex-config">Add these lines to <code>~/.codex/config.toml</code></label>
    <textarea class="plan-json mono" id="codex-config" rows="4" readonly spellcheck="false">[mcp_servers.pcp]
url = "{{ $endpoint }}"
bearer_token_env_var = "PCP_MCP_TOKEN"</textarea>
    <p>Restart Codex to load the connection.</p>
    <p class="hint">For other MCP clients, use <code>{{ $endpoint }}</code> with bearer token authentication.</p>
  </section>
  <section class="card padded">
    <div class="destination-heading"><h2>Usage this month</h2><span class="pill">{{ $plan->name ?? 'Self-hosted' }}</span></div>
    <p>{{ $usage }} {{ $usage === 1 ? 'call' : 'calls' }}{{ isset($plan->monthly_calls) ? ' of '.$plan->monthly_calls : '' }} · {{ $tokens->where('expires_at', '>', now())->count() }} unexpired tokens{{ isset($plan->max_tokens) ? ' of '.$plan->max_tokens : '' }}</p>
    @if($plan?->expires_at)<p class="hint">Plan expires {{ $plan->expires_at }} UTC</p>@endif
    <a href="{{ route('mcp.activity') }}">View activity</a>
  </section>
  </div>
</div>
<section class="card directory mcp-table" aria-labelledby="tokens">
  <div class="toolbar"><h2 id="tokens">Your tokens</h2></div>
  @if($tokens->isNotEmpty())
    <div class="scroll"><table>
      <thead><tr>
        <th scope="col">Name</th><th scope="col">Status</th><th scope="col">Created</th>
        <th scope="col">Last used</th><th scope="col">Expires</th><th scope="col">Actions</th>
      </tr></thead>
      <tbody>
      @foreach($tokens as $token)
        <tr>
          <td class="domain">{{ $token->name }} <a href="{{ route('mcp.activity', ['token' => $token->id]) }}">#{{ $token->id }}</a>
            <details><summary>Permissions</summary>
              <p>{{ implode(', ', $token->permissions()) }}</p>
              <p>{{ $token->sites === null ? 'All assigned sites' : (implode(', ', $token->sites) ?: 'No sites') }}</p>
            </details>
          </td>
          <td data-label="Status">
            @if($plan?->expires_at && $plan->expires_at <= now()->toDateTimeString())
              <span class="pill">Plan expired</span>
            @elseif($token->validFor($user))
              <span class="pill live">Active</span>
            @else
              <span class="pill">{{ $token->expires_at->isPast() ? 'Expired' : 'Inactive' }}</span>
            @endif
          </td>
          <td data-label="Created">{{ $token->created_at->utc()->format('M j, Y H:i') }}</td>
          <td data-label="Last used">{{ $token->last_used_at?->utc()->format('M j, Y H:i') ?? 'Never' }}</td>
          <td data-label="Expires">{{ $token->expires_at->utc()->format('M j, Y H:i') }}</td>
          <td>
            <form method="post" action="{{ route('mcp.destroy', $token) }}">
              @csrf @method('DELETE')
              <button aria-label="Revoke {{ $token->name }}">Revoke</button>
            </form>
          </td>
        </tr>
      @endforeach
      </tbody>
    </table></div>
    <p class="foot">Times are in UTC. Last used updates at most once every five minutes.</p>
  @else
    <p class="empty">No tokens yet. Create a separate token for each connection.</p>
  @endif
</section>
@endsection
