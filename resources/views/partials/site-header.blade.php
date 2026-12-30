<a class="back" href="{{ route('sites.index') }}">← {{ auth()->user()->is_staff ? 'Sites' : 'My sites' }}</a>
<div class="heading site-heading">
  <h1 class="site-name">{{ $domain }}</h1>
  <div class="site-tools">
    @unless($nativeMode) @include('status') @endunless
    <x-public-site :domain="$domain"/>
  </div>
</div>
@if(count($tabs) > 1)
  <nav class="site-tabs" aria-label="Site navigation">
    @foreach($tabs as $key => $title)
      <a href="{{ route('sites.show', $key === 'overview' ? $domain : [$domain, 'tab' => $key]) }}"
         @if($tab === $key) aria-current="page" @endif>{{ $title }}</a>
    @endforeach
  </nav>
@endif
