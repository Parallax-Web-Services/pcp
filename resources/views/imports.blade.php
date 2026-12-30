@extends('layout')
@section('title', 'Parachute imports')
@section('body')
<div class="heading"><h1>Parachute imports</h1></div>
@unless(config('pcp.native_socket'))
<section class="card transfer-card">
  <h2>Transfer a cPanel website</h2>
  <p class="muted">Copy a website and its database into a private site on this host.</p>
  <div class="entry-actions"><a class="button primary" href="{{ route('transfers.create',['from'=>'live']) }}"><x-icon name="server"/>From a live account</a>
    <a class="button" href="{{ route('transfers.create',['from'=>'backup']) }}"><x-icon name="upload"/>Upload a full-account backup</a></div>
</section>
@include('partials.transfer-jobs')
@endunless
<div class="columns">
  <section class="card padded">
    <h2>Review a hosting inventory</h2>
    <p class="muted">Choose a file from one source server. You can review its sites before adding them to {{ $panelBrand->shortName }}.</p>
    <form action="{{ route('imports.store') }}" method="post" enctype="multipart/form-data">
      @csrf
      <label for="kind">File format</label>
      <select name="kind" id="kind"><option value="parachute">Parachute hosting manifest</option><option value="forge">Laravel Forge site-list JSON</option><option value="whm">cPanel / WHM listaccts JSON</option><option value="cpanel-domains">cPanel account-file domain list</option><option value="plesk">Plesk domain list</option></select>
      <label for="inventory">Inventory file</label><input id="inventory" name="inventory" type="file" accept=".json,.txt,.list,application/json,text/plain" required>
      <p class="hint">JSON or plain text, up to 4 MiB.</p>
      <button class="primary">Preview sites</button>
    </form>
  </section>
  <aside class="card padded"><h2>Prepare the file</h2>
    <dl>
      <dt>Parachute</dt><dd>In the offline hosting planner, choose “My own server or VM” and download the manifest.</dd>
      <dt>Forge</dt><dd>Export the site list for one server. Include every page.</dd>
      <dt>cPanel / WHM</dt><dd>Export primary domains using <code>whmapi1 --output=json listaccts want=domain</code>. The capture helper can also read local account files.</dd>
      <dt>cPanel migration decisions</dt><dd>Run <code>tools/cpanel-inventory.pl</code> on the source using cPanel's Perl. Add public DNS evidence with <code>tools/parachute-manifest.py parachute inventory.json --check-dns --output review.json</code>. Upload the review as a Parachute hosting manifest.</dd>
      <dt>Plesk</dt><dd>Save the output of <code>plesk bin site --list</code>, one domain per line.</dd>
    </dl>
    <a class="button" href="{{ route('imports.toolkit') }}">Download Parachute tools</a>
    <p class="hint">Includes the cPanel inventory collector and the workstation commands for transferring and archiving reviewed sites.</p>
  </aside>
</div>
<section class="card">
  <div class="toolbar"><h2>Import history</h2></div>
  @if($batches->isEmpty())
    <p class="empty">No inventories received yet.</p>
  @else
    <div class="scroll"><table>
      <thead><tr><th>Source</th><th>Sites</th><th>Received (UTC)</th><th>Status</th></tr></thead>
      <tbody>
      @foreach($batches as $batch)
        <tr><td><a href="{{ route('imports.show', $batch) }}">{{ $batch->document['sourceServer'] ?? $batch->document['source'] }}</a></td><td>{{ count($batch->document['sites']) }}</td>
          <td>{{ $batch->created_at->format('M j, H:i') }}</td><td>
            @if(isset($batch->document['sourceServer']))
              {{ collect($batch->document['sites'])->where('decision.action','review')->count() }} awaiting a decision
            @else
              {{ $batch->applied_at ? 'Added to directory' : 'Awaiting review' }}
            @endif
          </td></tr>
      @endforeach
      </tbody>
    </table></div>
  @endif
</section>
@endsection
