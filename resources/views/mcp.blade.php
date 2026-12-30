@extends('layout')
@section('title', 'MCP connections')
@section('body')
<div class="heading">
  <div>
    <h1>MCP connections</h1>
    <p class="muted">Connect an AI assistant to {{ $panelBrand->shortName }} with read-only access to
      {{ $user->is_staff ? 'your sites and the server directory' : 'the sites assigned to your hosting account' }}.</p>
  </div>
</div>
@if($plain)
  <section class="card padded client-secret" aria-labelledby="new-token">
    <h2 id="new-token">Copy your token now</h2>
    <p>This token appears only once. Save it in a password manager and keep it out of chat and source control.</p>
    <code id="mcp-token" tabindex="0">{{ $plain }}</code>
    <p><a class="button" href="{{ route('mcp.index') }}">Hide token</a></p>
  </section>
@endif
<div class="client-grid">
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
    <button class="primary">Create token</button>
  </form>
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
</div>
<section class="card directory" aria-labelledby="tokens">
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
          <td class="domain">{{ $token->name }}</td>
          <td data-label="Status">
            @if($token->validFor($user))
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
