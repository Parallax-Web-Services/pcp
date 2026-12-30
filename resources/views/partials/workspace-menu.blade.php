<div class="workspace-menu" id="workspace-menu">
  @if($user->is_staff || ! $user->client->temporary_until)
    <nav aria-label="Main navigation">
      <a href="{{ route('sites.index') }}" @if(request()->routeIs('sites.*')) aria-current="page" @endif>
        <x-icon name="globe"/> {{ $user->is_staff ? 'Sites' : 'My sites' }}
      </a>
      @if($user->is_staff)
        <a href="{{ route('nodes.index') }}" @if(request()->routeIs('nodes.*','hosting-plan.*')) aria-current="page" @endif>
          <x-icon name="server"/> <span>Servers<small>Nodes &amp; Aperture</small></span>
        </a>
        <a href="{{ route('clients.index') }}" @if(request()->routeIs('clients.*')) aria-current="page" @endif>
          <x-icon name="users"/> Clients
        </a>
        <a href="{{ route('imports.index') }}" @if(request()->routeIs('imports.*','transfers.*')) aria-current="page" @endif>
          <x-icon name="migrate"/> <span>Migrations<small>Parachute imports</small></span>
        </a>
        <a href="{{ route('hedwig.index') }}" @if(request()->routeIs('hedwig.*')) aria-current="page" @endif>
          <x-icon name="mail"/> <span>Email<small>HEDWIG</small></span>
        </a>
      @endif
      @if(app(\App\Services\InfinityWorkspace::class)->allowed())
        <a href="{{ route('infinity.index') }}" @if(request()->routeIs('infinity.*')) aria-current="page" @endif>
          <x-icon name="infinity"/> Infinity Builder
        </a>
      @endif
      @if($user->is_staff)
        <a href="{{ route('branding.edit') }}" @if(request()->routeIs('branding.*','kits.*')) aria-current="page" @endif>
          <x-icon name="palette"/> Branding
        </a>
      @endif
      <a href="{{ route('mcp.index') }}" @if(request()->routeIs('mcp.*')) aria-current="page" @endif>
        <x-icon name="link"/> MCP connections
      </a>
      @unless($user->is_staff)
        <a href="{{ route('password.edit') }}" @if(request()->routeIs('password.*')) aria-current="page" @endif>
          <x-icon name="account"/> My account
        </a>
      @endunless
    </nav>
  @endif
  <div class="workspace-account">
    <div><strong>{{ $user->username }}</strong><small>{{ $user->is_staff ? 'Operator' : 'Client' }}</small></div>
    <form action="{{ route('logout') }}" method="post">@csrf <button title="Sign out" aria-label="Sign out"><x-icon name="logout"/></button></form>
  </div>
</div>
