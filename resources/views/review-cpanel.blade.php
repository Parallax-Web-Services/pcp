@extends('layout')
@section('title', 'Migration review · '.$batch->document['sourceServer'])
@section('body')
@php
  $actions = ['migrate'=>['Migrate','Prepare a private website.'], 'archive'=>['Archive','Keep files and databases offline.'], 'skip'=>['Skip','Leave this site out of the run.']];
  $remaining = $counts->get('review', 0);
  $done = $rows->count() - $remaining;
@endphp
<div class="review-shell">
  <a class="back icon-link" href="{{ route('imports.index') }}"><x-icon name="left"/> Parachute imports</a>
  <header class="review-heading">
    <div><p class="eyebrow"><x-icon name="server"/> {{ $batch->document['sourceServer'] }} @if($siteConnected)<span class="source-connected"><x-icon name="link"/>Connected</span>@endif</p><h1>Migration review</h1></div>
    <details class="review-picker fold"><summary><x-icon name="list"/> Jump to a site <x-icon name="down"/></summary><nav aria-label="Choose a site">
      @foreach($rows as $item)
        <a href="{{ route('imports.show',[$batch,'site'=>$item['domain']]) }}" @if(($row['domain'] ?? null) === $item['domain']) aria-current="step" @endif>{{ $item['domain'] }} <span>{{ $actions[$item['decision']['action']][0] ?? 'Pending' }}</span></a>
      @endforeach
    </nav></details>
  </header>
  <section class="review-progress" aria-label="Review progress, {{ $remaining }} awaiting a decision">
    <div class="progress-line"><strong>{{ $done }} of {{ $rows->count() }} decided</strong>
    <div class="decision-totals">@foreach($actions as $key=>$details)<span><x-icon :name="$key"/>{{ $counts->get($key,0) }} {{ $details[0] }}</span>@endforeach</div></div>
    <progress value="{{ $done }}" max="{{ max(1,$rows->count()) }}">{{ $done }} of {{ $rows->count() }}</progress>
  </section>
  @if($batch->document['additionalPagesAdvertised'])<p class="notice">The source has another page of inventory. This review covers the uploaded sites.</p>@endif
  @if($batch->document['inventoryType'] === 'sample')<p class="notice">Sample inventory</p>@endif
  @if($row)
    @php($choice = $row['decision'])
    <section class="card site-step" id="site-{{ $row['domain'] }}" aria-labelledby="step-domain">
      <div class="step-heading">
        <div class="step-emblem"><x-icon name="globe"/></div>
        <div><p class="step-counter">Site {{ $position + 1 }} of {{ $rows->count() }}</p><h2 id="step-domain">{{ $row['domain'] }}</h2></div>
        <div class="step-nav">
          @if($position > 0)<a class="button" aria-label="Previous site" href="{{ route('imports.show',[$batch,'site'=>$rows[$position-1]['domain']]) }}"><x-icon name="left"/></a>@endif
          @if($position + 1 < $rows->count())<a class="button" aria-label="Next site" href="{{ route('imports.show',[$batch,'site'=>$rows[$position+1]['domain']]) }}"><x-icon name="right"/></a>@endif
        </div>
      </div>
      <div class="site-facts"><span><x-icon name="server"/> {{ $row['sourceAccount'] }}</span><span><x-icon name="folder"/> {{ $row['documentRoot'] ?? 'Unverified root' }}</span><span>Source IP {{ implode(', ', $row['sourceAddresses']) ?: 'unverified' }}</span></div>
      @include('partials.infinity-link', ['sourceDomain' => $row['domain'], 'sourceAliases' => $row['aliases'] ?? []])
      <div class="step-columns"><div class="wizard-dns">
        <div class="section-line"><h3>Public DNS</h3><form data-dns-refresh method="post" action="{{ route('imports.dns',[$batch,$row['domain']]) }}">@csrf<button class="quiet" type="submit"><x-icon name="refresh"/><span>Refresh DNS</span></button></form></div>
        <div data-dns-result>@include('partials.review-dns', ['row'=>$row])</div>
        <div role="status" aria-live="polite" class="hint feedback" data-dns-message></div>
      </div>
      <form class="decision-form" method="post" action="{{ route('imports.decision',[$batch,$row['domain']]) }}">@csrf
        <input type="hidden" name="version" value="{{ \App\Models\ImportBatch::choiceVersion($row) }}">
        <fieldset><legend>What should happen to this site?</legend>
          <div class="action-options">@foreach($actions as $key=>[$label,$help])
            <label class="action-option"><input type="radio" name="action" value="{{ $key }}" @checked(old('action',$choice['action'])===$key) required><span><x-icon :name="$key"/><b>{{ $label }}</b><small>{{ $help }}</small></span></label>
          @endforeach</div>
        </fieldset>
        @if($row['filesRoot'] && $row['filesRoot']!==$row['documentRoot'])<p class="hint">Archive includes <code>{{ $row['filesRoot'] }}</code>. Live transfer of this application layout needs custom runtime settings.</p>@endif
        <details class="fold db-fold" @if($choice['databaseMode']!=='auto') open @endif><summary><x-icon name="database"/>Database selection <x-icon name="down"/></summary>
          <div class="fold-body"><label>Database mode<select name="databaseMode">@foreach(['auto'=>'Detect from site configuration','selected'=>'Use selected databases','none'=>'Site uses no database'] as $key=>$label)<option value="{{ $key }}" @selected(old('databaseMode',$choice['databaseMode'])===$key)>{{ $label }}</option>@endforeach</select></label>
          @foreach($row['accountDatabases'] ?? [] as $db)<label class="check"><input type="checkbox" name="databases[]" value="{{ $db }}" @checked(in_array($db,old('databases',$choice['databases']),true))> {{ $db }}</label>@endforeach</div>
        </details>
        <div class="step-footer"><a class="icon-link" href="{{ route('imports.checklist',[$batch,$row['domain']]) }}"><x-icon name="list"/>Site checklist</a>
          <button class="primary">Save and continue <x-icon name="right"/></button></div>
      </form></div>
      @if($choice['action']!=='review')<form class="return-pending" action="{{ route('imports.decision',[$batch,$row['domain']]) }}" method="post">@csrf<input type="hidden" name="action" value="review"><input type="hidden" name="databaseMode" value="auto"><input type="hidden" name="version" value="{{ \App\Models\ImportBatch::choiceVersion($row) }}"><button class="quiet">Return to pending</button></form>@endif
    </section>
  @else
    <div class="card review-complete"><x-icon name="check"/><div><h2>Review complete</h2><p>You've saved a decision for each site.</p></div></div>
  @endif
  @include('partials.review-run')
  <details class="fold review-tools"><summary><x-icon name="download"/> Downloads and directory <x-icon name="down"/></summary><div class="tool-links">
    <a href="{{ route('imports.download',$batch) }}">Download manifest</a><a href="{{ route('imports.toolkit') }}">Download transfer and archive tools</a>
    @if($counts->get('migrate',0))<form method="post" action="{{ route('imports.apply',$batch) }}">@csrf<button class="quiet">Add marked migrations to the site directory</button></form>@endif
  </div></details>
</div>
@endsection
