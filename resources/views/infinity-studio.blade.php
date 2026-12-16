<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta name="csrf-token" content="{{ csrf_token() }}">
  <title>{{ $props['site']['draft']['name'] ?? 'New site' }} · Infinity Builder · PCP</title>
  <link rel="icon" href="{{ asset('parallax-mark.svg') }}">
  @foreach(\App\Http\Controllers\InfinityController::assets() as $file)
    @if(str_ends_with($file, '.css'))
      <link rel="stylesheet" href="{{ route('infinity.asset', $file) }}">
    @else
      <script type="module" src="{{ route('infinity.asset', $file) }}"></script>
    @endif
  @endforeach
</head>
<body>
  <div id="pcp-infinity" data-studio="{{ json_encode($props, JSON_THROW_ON_ERROR) }}"></div>
</body>
</html>
