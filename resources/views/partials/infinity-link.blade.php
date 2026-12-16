@if($builder = app(\App\Services\InfinityWorkspace::class)->match($sourceDomain, $sourceAliases))
  <section class="builder-banner" aria-label="Infinity Builder">
    <div>
      <small>Infinity Builder · {{ app(\Parallax\Infinity\Edition::class)->name() }}</small>
      <strong>{{ $builder['name'] }}</strong>
      <span>{{ $builder['primary'] }} · {{ $builder['published'] === $builder['version'] ? 'Published' : 'Draft' }} v{{ $builder['version'] }}</span>
    </div>
    <a class="button" href="{{ route('infinity.preview', $builder['slug']) }}" target="_blank" rel="noopener">Preview</a>
    <a class="button primary" href="{{ route('infinity.studio', $builder['slug']) }}">Edit in Infinity</a>
  </section>
@endif
