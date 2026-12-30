@extends('layout')
@section('title', 'Cloud nodes')
@section('body')
<div class="heading"><h1>Servers</h1></div>
@include('partials.server-tabs')
@if($nodes === null)
  <p class="notice error" role="alert">The shared directory is unavailable. Check the directory server and this node’s credentials.</p>
@else
  <section class="card directory node-directory">
    <div class="toolbar">
      <h2>Cloud hostnames <small>{{ count($nodes) }}</small></h2>
      <span class="muted">{{ $follower ? 'Read-only replica' : 'Directory server' }}</span>
    </div>
    @if($nodes)
      <table>
        <thead><tr>
          <th scope="col">Hostname</th>
          @unless($follower)<th scope="col">Provider</th>@endunless
          <th scope="col">Public addresses</th>
          <th scope="col">Routing</th>
          @unless($follower)<th scope="col">Directory</th>@endunless
        </tr></thead>
        <tbody>
        @foreach($nodes as $hostname => $ips)
          <tr>
            <td><strong>{{ $hostname }}</strong> @if($local === $hostname)<span class="pill">This node</span>@endif</td>
            @unless($follower)
              <td data-label="Provider">
                @if($providers->has($hostname))
                  <span class="node-provider">{{ $providers->get($hostname) }}</span>
                @else
                  <span class="muted">Unassigned</span>
                @endif
              </td>
            @endunless
            <td data-label="Public addresses"><span class="mono">{{ implode(', ', $ips) }}</span></td>
            <td data-label="Routing">{{ max(array_intersect_key($shared, array_flip($ips))) > 1 ? 'Shared IP' : 'Unique IP' }}</td>
            @unless($follower)
            <td>
              <details>
                <summary>Manage</summary>
                <form method="post" action="{{ route('nodes.save') }}">
                  @csrf
                  <input type="hidden" name="hostname" value="{{ $hostname }}">
                  <label for="provider-{{ $loop->index }}">Hosting provider</label>
                  <input id="provider-{{ $loop->index }}" name="provider" value="{{ $providers->get($hostname) }}" list="hosting-providers" maxlength="64" placeholder="Unassigned">
                  <label for="ips-{{ $loop->index }}">Public addresses</label>
                  <input id="ips-{{ $loop->index }}" name="addresses" value="{{ implode(', ', $ips) }}" required maxlength="512">
                  <button>Save changes</button>
                </form>
                @if($hostname !== $local)
                  <form method="post" action="{{ route('nodes.remove', $hostname) }}">
                    @csrf @method('DELETE')
                    <button>Remove and revoke access</button>
                  </form>
                @endif
              </details>
            </td>
            @endunless
          </tr>
        @endforeach
        </tbody>
      </table>
    @else
      <p class="empty">Register {{ $local ?: 'this server' }} and its public addresses to start checking site destinations.</p>
    @endif
    <div class="foot">Sites compare public DNS with these addresses. A shared IP can serve several hostnames. The address alone cannot identify the server handling a request.</div>
  </section>
  @if($fleet ?? null)
    <section class="card padded client-access" aria-labelledby="fleet-heading">
      <h2 id="fleet-heading">Hosting by server</h2>
      <p class="hint">Host records show configured sites and services. Expected names come from site settings. Recent DNS answers can match several servers on a shared IP.</p>
      @foreach($fleet['servers'] as $server)
        @php($services = $server['services'])
        <details>
          <summary>
            {{ $server['hostname'] ?? 'This installation' }}
            <span class="muted">
              · {{ $server['sites'] === null ? 'No host report' : count($server['sites']).' '.Str::plural('site', count($server['sites'])) }}
              · {{ count($server['expectedDomains']) }} expected {{ Str::plural('name', count($server['expectedDomains'])) }}
            </span>
            @if($server['stale'])<span class="pill">Stale report</span>@endif
          </summary>
          <dl class="builder-details">
            <div>
              <dt>Evidence</dt>
              <dd>
                {{ match ($server['source']) {
                    'native_routes' => 'Local Aperture routes', 'local_receipts' => 'Local host records',
                    'peer_snapshot' => 'Authenticated peer report', 'local_unavailable' => 'Local host records unavailable',
                    default => 'Directory only',
                } }}
                @if($server['reportedAt'])
                  · {{ gmdate('M j, Y H:i', strtotime($server['reportedAt'])) }} UTC
                  @if($server['stale']) · Over 15 minutes old @endif
                @endif
              </dd>
            </div>
            @if(isset($services['managedSites']))
              <div>
                <dt>Configured services</dt>
                <dd>
                  @if($services['nativeRoutes']){{ $services['nativeRoutes'] }} native routes · @endif
                  @if($services['phpVersions'])PHP {{ implode(', ', $services['phpVersions']) }} · @endif
                  {{ $services['mysqlDatabases'] }} reported MySQL {{ Str::plural('database', $services['mysqlDatabases']) }}
                  · {{ $services['wordpressSites'] }} WordPress {{ Str::plural('site', $services['wordpressSites']) }}
                </dd>
              </div>
            @endif
            @if(isset($services['mailRelay']))
              <div><dt>Mail relay</dt><dd>{{ ucfirst($services['mailRelay']['state']) }} · {{ gmdate('M j, Y H:i', strtotime($services['mailRelay']['checkedAt'])) }} UTC</dd></div>
            @endif
            <div><dt>Expected names</dt><dd>{{ implode(', ', $server['expectedDomains']) ?: 'None assigned' }}</dd></div>
            <div><dt>Recent DNS matches</dt><dd>{{ implode(', ', $server['observedDomains']) ?: 'No matching addresses in current checks' }}</dd></div>
            @foreach($server['checks'] as $check)
              <div>
                <dt>{{ $check['domain'] }}</dt>
                <dd>
                  {{ ucfirst(str_replace('_', ' ', $check['status'])) }} · {{ gmdate('H:i', strtotime($check['checkedAt'])) }} UTC
                  @if($check['earliestCertificateExpiry']) · Public TLS expires {{ gmdate('M j, Y', strtotime($check['earliestCertificateExpiry'])) }} @endif
                </dd>
              </div>
            @endforeach
          </dl>
          @foreach($server['sites'] ?? [] as $site)
            <details>
              <summary>{{ $site['primary'] }} <span class="muted">· {{ ucfirst(str_replace('_', ' ', $site['localStatus'])) }}</span></summary>
              <dl class="builder-details">
                <div><dt>Host record</dt><dd>
                  @if($server['local'])<a href="{{ route('sites.show', $site['record']) }}">{{ $site['record'] }}</a>@else{{ $site['record'] }}@endif
                  @if($site['receiptUpdatedAt']) · Updated {{ gmdate('M j, Y H:i', strtotime($site['receiptUpdatedAt'])) }} UTC @endif
                </dd></div>
                <div><dt>Attached names</dt><dd>{{ implode(', ', $site['domains']) }}</dd></div>
                @if($site['localStatus'] !== 'route_configured')
                  <div><dt>Runtime</dt><dd>{{ $site['php'] ? 'PHP '.$site['php'] : 'Not reported' }} @if($site['database']) · MySQL provisioned @endif @if($site['wordpress']) · WordPress @endif</dd></div>
                  <div><dt>Active release</dt><dd>{{ $site['activeReleasePrefix'] ?? 'None' }}
                    @if($site['activeInstalledAt']) · Installed {{ gmdate('M j, Y H:i', strtotime($site['activeInstalledAt'])) }} UTC @endif
                    @if($site['releaseCount'] !== null) · {{ $site['releaseCount'] }} recorded @endif
                  </dd></div>
                  <div><dt>Backups</dt><dd>{{ $site['backupCount'] ?? 'Not reported' }}</dd></div>
                  <div><dt>Schedules</dt><dd>{{ $site['scheduleCount'] ?? 'Not reported' }} @if($site['importedScheduleCount']) · {{ $site['importedScheduleCount'] }} imported @endif</dd></div>
                  <div><dt>Preview TLS expiry</dt><dd>{{ $site['previewCertificateExpiresAt'] ? gmdate('M j, Y', strtotime($site['previewCertificateExpiresAt'])) : 'Not reported' }}</dd></div>
                @endif
              </dl>
            </details>
          @endforeach
        </details>
      @endforeach
      @if($fleet['unregisteredTargets'])
        <p class="hint">These expected destinations are missing from the server directory.</p>
        <ul>@foreach($fleet['unregisteredTargets'] as $entry)<li>{{ $entry['domain'] }} → {{ $entry['node'] }}</li>@endforeach</ul>
      @endif
    </section>
  @else
    <p class="notice">Hosting reports are unavailable. The directory is still available.</p>
  @endif
  @unless($follower)
    <datalist id="hosting-providers">
      @foreach($providers->uniqueStrict() as $provider)
        <option value="{{ $provider }}"></option>
      @endforeach
    </datalist>
    <section class="card padded destination-form">
      <h2>Register a hostname</h2>
      <p class="hint">Use the public addresses where the node accepts web traffic. Saving a hostname changes destination checks on connected nodes and leaves public DNS unchanged.</p>
      <form method="post" action="{{ route('nodes.save') }}">
        @csrf
        <div class="columns">
          <div>
            <label for="hostname">Node hostname</label>
            <input id="hostname" name="hostname" value="{{ old('hostname', isset($nodes[$local]) ? '' : $local) }}" required maxlength="253" placeholder="node.example.com">
          </div>
          <div>
            <label for="addresses">Public IPv4 or IPv6 addresses</label>
            <input id="addresses" name="addresses" value="{{ old('addresses') }}" required maxlength="512" placeholder="Separate addresses with commas">
          </div>
        </div>
        <label for="provider">Hosting provider <span class="muted">(optional)</span></label>
        <input id="provider" name="provider" value="{{ is_string(old('provider')) ? old('provider') : '' }}" list="hosting-providers" maxlength="64" placeholder="Choose a provider or enter a new one">
        <button class="primary">Register hostname</button>
      </form>
    </section>
  @endunless
@endif
@endsection
