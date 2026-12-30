@if($items->hasPages())
  <nav class="client-actions" aria-label="Pagination">
    @if($items->previousPageUrl())<a href="{{ $items->previousPageUrl() }}">Previous</a>@endif
    <span>Page {{ $items->currentPage() }}</span>
    @if($items->nextPageUrl())<a href="{{ $items->nextPageUrl() }}">Next</a>@endif
  </nav>
@endif
