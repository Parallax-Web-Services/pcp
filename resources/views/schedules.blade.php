<section class="card">
  <div class="toolbar"><h2>Scheduled jobs</h2></div>
  @if($state['schedules'] ?? [])
    <div class="scroll"><table>
      <thead><tr><th>Name</th><th>PHP entry point</th><th>Schedule (UTC)</th><th>Status</th></tr></thead>
      <tbody>
      @foreach($state['schedules'] as $job)
        <tr><td>{{ $job['name'] }}</td><td class="mono">{{ $job['script'] }} {{ implode(' ', $job['arguments']) }}</td><td>{{ $job['frequency'] }}</td>
          <td>
            @if($job['enabled'])
              <form method="post" action="{{ route('sites.action', $domain) }}">
                @csrf <input type="hidden" name="operation" value="disable-job"><input type="hidden" name="name" value="{{ $job['name'] }}">
                <button aria-label="Disable {{ $job['name'] }}">Disable</button>
              </form>
            @else Disabled @endif
          </td>
        </tr>
      @endforeach
      </tbody>
    </table></div>
  @else <p class="empty">No jobs scheduled.</p> @endif
  @if($state['restored_schedules'] ?? [])
    <div class="foot"><strong>Jobs from the backup</strong><p>Review these before enabling them on this copy.</p>
      <ul>@foreach($state['restored_schedules'] as $job)<li>{{ $job['name'] }} · {{ $job['frequency'] }} · <code>{{ $job['script'] }} {{ implode(' ', $job['arguments']) }}</code></li>@endforeach</ul>
    </div>
  @endif
  <details class="padded">
    <summary>Add or update a PHP job</summary>
    <form method="post" action="{{ route('sites.action', $domain) }}">
      @csrf <input type="hidden" name="operation" value="schedule">
      <label for="job-name">Job name</label><input name="name" id="job-name" maxlength="32" required placeholder="hourly-report">
      <label for="script">Script in the current release</label><input name="script" id="script" required placeholder="jobs/report.php">
      <label for="args">Arguments (optional)</label><input name="arguments" id="args" placeholder="schedule:run">
      <label for="frequency">Frequency (UTC)</label>
      <select name="frequency" id="frequency"><option value="hourly">Hourly</option><option value="1min">Every minute</option><option value="5min">Every five minutes</option><option value="daily">Daily</option><option value="weekly">Weekly</option></select>
      <p class="hint">The job runs as this site's PHP and database user. Saving an existing job name updates its schedule.</p>
      <button class="primary">Enable job</button>
    </form>
  </details>
</section>
