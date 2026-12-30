<nav class="site-tabs" aria-label="Server navigation">
  <a href="{{ route('nodes.index') }}" @if(request()->routeIs('nodes.*')) aria-current="page" @endif>Cloud nodes</a>
  <a href="{{ route('hosting-plan.show') }}" @if(request()->routeIs('hosting-plan.*')) aria-current="page" @endif>Aperture plan</a>
</nav>
