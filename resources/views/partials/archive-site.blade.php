@if(auth()->user()->is_staff)
  <section class="card padded archive-site">
    <div>
      <h2>Archive site</h2>
      <p class="muted">Move this site out of the directory and pause client access to its hosting controls. Hosting, scheduled jobs, DNS and Infinity stay unchanged.</p>
      <p class="hint">You can restore the site or delete its PCP entry from <a href="{{ route('sites.archived') }}">Archived sites</a>.</p>
    </div>
    <form method="post" action="{{ route('sites.archive', $domain) }}">
      @csrf
      <button><x-icon name="archive"/> Archive site</button>
    </form>
  </section>
@endif
