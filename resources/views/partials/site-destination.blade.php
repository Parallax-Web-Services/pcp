@if(\App\Services\SiteDns::publicName($domain))
  <section class="card padded destination-form">
    <h2>Expected destination</h2>
    <p class="hint">Set where this site should point. These checks leave DNS, routing and site content unchanged.</p>
    @if(! $nodes)
      <p class="muted">Check the <a href="{{ route('nodes.index') }}">cloud directory</a> before choosing a destination.</p>
    @else
      <form method="post" action="{{ route('sites.destination', $domain) }}">
        @csrf
        <label for="node">Expected node</label>
        <select id="node" name="node" @required(! isset($nodes[$local]))>
          @if(! isset($nodes[$target['node']]))<option value="" disabled selected>Choose a registered hostname</option>@endif
          @foreach($nodes as $hostname => $ips)
            <option value="{{ $hostname === $local ? '' : $hostname }}" @selected(old('node', $target['node']) === $hostname)>{{ $hostname }}{{ $hostname === $local ? ' (this node)' : '' }} · {{ implode(', ', $ips) }}</option>
          @endforeach
        </select>
        <label for="title">Expected homepage title <span class="muted">(optional)</span></label>
        <input type="text" id="title" name="title" value="{{ old('title', $target['title']) }}" maxlength="200" placeholder="The exact title shown in the browser tab">
        <p class="hint">Use a title to catch the wrong site on a shared IP. If the homepage redirects, use the redirect field instead.</p>
        <label for="redirect">Expected HTTPS redirect <span class="muted">(optional)</span></label>
        <input type="url" id="redirect" name="redirect" value="{{ old('redirect', $target['redirect']) }}" maxlength="512" placeholder="https://example.com/welcome">
        <p class="hint">{{ $panelBrand->shortName }} checks the first redirect from https://{{ $domain }}/ on each matching address. Use the exact destination without a query or fragment.</p>
        <button class="primary">Save destination</button>
        <a href="{{ route('nodes.index') }}">View cloud nodes</a>
      </form>
    @endif
  </section>
@endif
