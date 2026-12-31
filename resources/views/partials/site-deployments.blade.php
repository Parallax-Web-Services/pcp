@php
  $staff = auth()->user()->is_staff;
  $active = $state['active'] ?? null;
  $path = $state['deployment']['path'] ?? '';
  $check = $state['deployment']['last_check'] ?? null;
  $events = $state['deployment']['events'] ?? [];
  $checked = $path !== '' && $active && ($check['release'] ?? null) === $active;
  $healthy = $checked && ($check['ok'] ?? false) === true;
  $utc = fn ($time) => str_replace(['T', '+00:00', 'Z'], [' ', '', ''], $time);
  $field = fn ($key, $default = '') => is_string(old($key)) ? old($key) : $default;
@endphp
<div class="deployments">
  @if($state)
    <div class="deploy-tools">
      @if($staff)
        <section class="card padded" aria-labelledby="github-heading">
          <header>
            <h2 id="github-heading">GitHub</h2>
            @if($github)<span class="pill prepared">{{ $github->automatic ? 'Automatic' : 'Manual' }}</span>@endif
          </header>
          @if(!$github)
            <p class="hint">Connect a branch to review its latest commit before deploying.</p>
            <form method="post" action="{{ route('sites.deployments', $domain) }}">
              @csrf
              <input type="hidden" name="operation" value="connect">
              <div class="repo-fields">
                <label>Repository
                  <input name="repository" placeholder="owner/repository" value="{{ $field('repository') }}" maxlength="140" required spellcheck="false" autocapitalize="none" autocomplete="off">
                </label>
                <label>Branch
                  <input name="branch" value="{{ $field('branch', 'main') }}" maxlength="200" required spellcheck="false" autocapitalize="none" autocomplete="off">
                </label>
              </div>
              <p class="hint">Use a deployable repository with the site files in <code>{{ $state['webroot'] ?? 'public' }}/</code>. Private repositories need read access on the host.</p>
              <button class="primary"><x-icon name="link"/> Connect repository</button>
            </form>
          @else
            @php
              $current = $github->head === $active;
              $canEnable = $current && $github->last_deployed === $active && $healthy;
            @endphp
            <p class="repo-branch"><strong>{{ $github->repository }}</strong> <code>{{ $github->branch }}</code></p>
            <div class="deploy-row">
              <a class="mono" title="{{ $github->head }}" href="https://github.com/{{ $github->repository }}/commit/{{ $github->head }}" target="_blank" rel="noopener noreferrer">
                {{ substr($github->head, 0, 12) }} <x-icon name="external"/>
              </a>
              @if($current)<span class="pill prepared">Current</span>@endif
              @if($github->checked_at)<small>Checked {{ $utc($github->checked_at) }} UTC</small>@endif
            </div>
            @if($github->last_error)<p class="notice error">{{ $github->last_error }}</p>@endif
            <div class="deploy-row">
              @if(!$current || $github->last_deployed !== $active)
                <form method="post" action="{{ route('sites.deployments', $domain) }}">
                  @csrf
                  <input type="hidden" name="operation" value="deploy">
                  <input type="hidden" name="connection" value="{{ $github->id }}">
                  <input type="hidden" name="release" value="{{ $github->head }}">
                  <input type="hidden" name="previous" value="{{ $active ?? 'empty' }}">
                  <button class="primary">Deploy commit</button>
                </form>
              @endif
              @foreach(['refresh' => 'Refresh', 'disconnect' => 'Disconnect'] as $operation => $label)
                <form method="post" action="{{ route('sites.deployments', $domain) }}">
                  @csrf
                  <input type="hidden" name="operation" value="{{ $operation }}">
                  <input type="hidden" name="connection" value="{{ $github->id }}">
                  <button>{{ $label }}</button>
                </form>
              @endforeach
            </div>
            <form class="auto-deploy" method="post" action="{{ route('sites.deployments', $domain) }}">
              @csrf
              <input type="hidden" name="operation" value="automatic">
              <input type="hidden" name="connection" value="{{ $github->id }}">
              <input type="hidden" name="enabled" value="{{ $github->automatic ? '0' : '1' }}">
              <button @disabled(!$github->automatic && !$canEnable) aria-describedby="deploy-mode">{{ $github->automatic ? 'Disable' : 'Enable' }} automatic deployments</button>
              <p id="deploy-mode" class="hint">
                @if($github->automatic || $canEnable)
                  Configured hosts check this branch every minute and deploy new commits.
                @else
                  Deploy the latest commit manually and pass a health check first.
                @endif
              </p>
            </form>
          @endif
        </section>
      @endif
      <section class="card padded" aria-labelledby="health-heading">
        <header>
          <h2 id="health-heading">Release health</h2>
          @if($checked)
            <span @class(['pill', 'live' => $healthy])>{{ $healthy ? 'Passed' : 'Failed' }}</span>
          @else
            <span class="pill prepared">{{ $path === '' ? 'Checks off' : 'Awaiting check' }}</span>
          @endif
        </header>
        @if($path !== '' && $active)
          <div class="deploy-row">
            <code title="{{ $active }}">{{ substr($active, 0, 12) }}</code>
            @if($checked)
              <small>{{ $utc($check['at']) }} UTC</small>
            @else
              <small>No result for the current release yet.</small>
            @endif
            @if($staff)
              <form method="post" action="{{ route('sites.deployments', $domain) }}">
                @csrf
                <input type="hidden" name="operation" value="check">
                <button><x-icon name="refresh"/> Check now</button>
              </form>
            @endif
          </div>
          @if($checked)<p class="hint">{{ $check['message'] }}</p>@endif
        @elseif($path !== '')
          <p class="hint">The host will check your first release when you deploy.</p>
        @else
          <p class="hint">Health checks can automatically roll back a failed deployment.</p>
        @endif
        @if($staff)
          <form method="post" action="{{ route('sites.deployments', $domain) }}">
            @csrf
            <input type="hidden" name="operation" value="health">
            <label for="health-path">Health check path</label>
            <div class="deploy-row">
              <input id="health-path" name="path" aria-describedby="path-hint" maxlength="256" placeholder="/health" value="{{ $field('path', $path) }}" spellcheck="false" autocapitalize="none" autocomplete="off">
              <button>Save path</button>
            </div>
            <p class="hint" id="path-hint">Use a local path that returns HTTP 2xx without a redirect. Saving tests the current release first. Clear the path to turn off checks and automatic deployments.</p>
          </form>
        @endif
      </section>
    </div>

    <section class="card directory" aria-labelledby="history">
      <div class="toolbar">
        <h2 id="history">Deployment history</h2>
        <a href="#releases">Site releases <x-icon name="down"/></a>
      </div>
      @if($events)
        <table>
          <thead><tr><th>Result</th><th>Release</th><th>Source</th><th>Time (UTC)</th></tr></thead>
          <tbody>
            @foreach($events as $event)
              @php
                $status = match ($event['status']) {
                    'activated' => 'Activated', 'rolled_back' => 'Rolled back', 'rollback_failed' => 'Rollback failed', default => 'Failed',
                };
                $source = match ($event['source']) {
                    'github' => $staff ? 'GitHub' : 'Repository', 'files' => 'File manager', 'bundle' => 'Git bundle',
                    'import' => 'Import', 'restore' => 'Restore', default => 'Manual',
                };
              @endphp
              <tr>
                <td>
                  <span @class(['pill', 'prepared' => $event['status'] === 'activated', 'error' => in_array($event['status'], ['failed', 'rollback_failed'], true)])>{{ $status }}</span>
                  <p class="hint">{{ $event['message'] }}</p>
                </td>
                <td data-label="Release">
                  <div>
                    <span class="mono" title="{{ $event['release'] }}">{{ substr($event['release'], 0, 12) }}</span>
                    @if($event['previous'])
                      <small>Previous <span class="mono" title="{{ $event['previous'] }}">{{ substr($event['previous'], 0, 12) }}</span></small>
                    @endif
                  </div>
                </td>
                <td data-label="Source">{{ $source }}</td>
                <td data-label="Time (UTC)"><time datetime="{{ $event['at'] }}">{{ $utc($event['at']) }}</time></td>
              </tr>
            @endforeach
          </tbody>
        </table>
      @else
        <p class="empty">New deployments and rollbacks will appear here.</p>
      @endif
    </section>
  @endif

  <section class="card directory" aria-labelledby="releases">
    <div class="toolbar">
      <h2 id="releases">Site releases</h2>
      @if($state)<a href="#history">Deployment history</a>@endif
    </div>
    @if($state['releases'] ?? [])
      <table>
        <thead><tr><th>Release ID</th><th>Installed (UTC)</th><th>Activation</th></tr></thead>
        <tbody>
        @foreach($state['releases'] as $release)
          <tr>
            <td class="mono" title="{{ $release['sha'] }}">{{ substr($release['sha'], 0, 14) }}</td>
            <td data-label="Installed (UTC)"><time datetime="{{ $release['installed'] }}">{{ $utc($release['installed']) }}</time></td>
            <td data-label="Activation">
              @if($active === $release['sha'])
                <span class="pill prepared">Current</span>
              @else
                <form action="{{ route('sites.action', $domain) }}" method="post">
                  @csrf <input type="hidden" name="operation" value="activate"><input type="hidden" name="release" value="{{ $release['sha'] }}">
                  <button aria-label="Activate release {{ substr($release['sha'], 0, 14) }}">Activate release</button>
                </form>
              @endif
            </td>
          </tr>
        @endforeach
        </tbody>
      </table>
    @else
      <p class="empty">No release deployed.</p>
    @endif
    @if($state && $staff)<p class="foot">Deploy a Git bundle on the hosting server with <code>sudo parallax-cp deploy {{ $domain }} SITE.bundle COMMIT</code>.</p>@endif
  </section>
</div>
