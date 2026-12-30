@extends('layout')
@section('title', 'File manager · Parallax CP')
@section('body')
<a class="back" href="{{ route('sites.files', $domain) }}">← Return to files</a>
<section class="card padded file-form">
  <h2>Check the active release</h2>
  <p class="notice error" role="alert">{{ $message }}</p>
  @if($text !== null)
    <label for="unsaved">Copy your changes before returning to the site.</label>
    <textarea readonly id="unsaved" class="plan-json mono" wrap="off">
{{ $text }}</textarea>
  @endif
</section>
@endsection
