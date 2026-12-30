<div class="heading"><h1>MCP connections</h1></div>
<nav class="site-tabs" aria-label="MCP">
  @foreach(['mcp.index' => 'Connections', 'mcp.activity' => 'Activity'] + (auth()->user()->is_staff ? ['mcp.approvals' => 'Approvals', 'mcp.plans' => 'Plans & usage'] : []) as $route => $label)
    <a href="{{ route($route) }}" @if(request()->routeIs($route, $route === 'mcp.index' ? 'mcp.store' : $route)) aria-current="page" @endif>{{ $label }}</a>
  @endforeach
</nav>
