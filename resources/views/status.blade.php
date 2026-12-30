@if($state['active'] ?? false)
  <span class="pill prepared" title="A release is installed locally. Check Destination for public traffic.">Deployed</span>
@elseif($state)
  <span class="pill prepared">Prepared</span>
@else
  <span class="pill">In directory</span>
@endif
