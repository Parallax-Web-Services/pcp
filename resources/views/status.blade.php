@if($state['active'] ?? false)
  <span class="pill live">Deployed</span>
@elseif($state)
  <span class="pill prepared">Prepared</span>
@else
  <span class="pill">In directory</span>
@endif
