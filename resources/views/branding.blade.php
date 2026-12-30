@extends('layout')
@section('title', 'Branding')
@section('body')
@php($settings = $panelBrand->settings)
<div class="heading">
  <h1>Branding</h1>
  <a class="button" href="{{ route('kits.index') }}">Startup kits <x-icon name="right"/></a>
</div>
<form class="brand-editor columns" method="post" action="{{ route('branding.save') }}" enctype="multipart/form-data">
  @csrf
  <div>
    <section class="card padded">
      <h2>Panel identity</h2>
      <p class="hint">Changes apply to sign-in and every operator and client account on this panel.</p>
      <label for="name">Panel name</label>
      <input id="name" name="name" value="{{ old('name', $settings->name ?? '') }}" placeholder="Harbor Hosting" required maxlength="48">
      <div class="brand-pair">
        <div>
          <label for="short_name">Short name</label>
          <input id="short_name" name="short_name" value="{{ old('short_name', $settings->short_name ?? '') }}" maxlength="18" placeholder="Harbor">
        </div>
        <div>
          <label for="organization">Organization</label>
          <input id="organization" name="organization" value="{{ old('organization', $settings->organization ?? '') }}" maxlength="48" placeholder="Optional byline">
        </div>
      </div>
      <label for="welcome">Sign-in message</label>
      <textarea id="welcome" name="welcome" rows="3" maxlength="160" placeholder="{{ \App\Services\PanelBrand::WELCOME }}">{{ old('welcome', $settings->welcome ?? '') }}</textarea>
      <label for="support_email">Public support email</label>
      <input id="support_email" type="email" name="support_email" value="{{ old('support_email', $settings->support_email ?? '') }}" placeholder="support@example.com" maxlength="254">
      <p class="hint">Leave the email blank to hide the help link.</p>
    </section>

    <section class="card padded">
      <h2>Appearance</h2>
      <label for="accent">Accent color</label>
      <div class="accent-field">
        <input type="color" id="accent" name="accent" value="{{ old('accent', $panelBrand->accent) }}" required>
        <output for="accent">{{ old('accent', $panelBrand->accent) }}</output>
      </div>
      <p class="hint">Button text adjusts automatically for contrast.</p>
      @foreach(['logo' => 'Logo', 'favicon' => 'Favicon'] as $slot => $label)
        <label for="{{ $slot }}">{{ $label }}</label>
        <input type="file" id="{{ $slot }}" name="{{ $slot }}" accept="image/png,image/jpeg" aria-describedby="{{ $slot }}-hint">
        <p class="hint" id="{{ $slot }}-hint">
          @if($slot === 'logo')
            PNG or JPEG, 16 to 1024 pixels per side, up to 512 KB. A letter mark appears when no logo is set.
          @else
            Square PNG or JPEG, 16 to 512 pixels, up to 128 KB. Defaults to your logo.
          @endif
        </p>
        @if($settings?->{'has_'.$slot})
          <label class="check"><input name="remove_{{ $slot }}" type="checkbox" value="1">Remove current {{ $slot }}</label>
        @endif
      @endforeach
      <button class="primary" type="submit">Save branding</button>
    </section>
  </div>

  <section class="card padded brand-preview" aria-label="Brand preview">
    <h2>Sign-in preview</h2>
    <p class="hint">Only you can see these changes until you save.</p>
    <div class="brand-window">
      <div class="brand-preview-tab">
        <span class="brand-art" data-art="favicon" data-saved="{{ $settings?->has_favicon ? 1 : 0 }}">
          @if($settings?->has_favicon || $settings?->has_logo)<img src="{{ $panelBrand->url('favicon') }}" alt="">@endif
          <canvas width="40" height="40" hidden></canvas>
          <b>{{ mb_strtoupper(mb_substr($panelBrand->shortName, 0, 1)) }}</b>
        </span>
        <span>Sign in · <span data-product>{{ $panelBrand->title }}</span></span>
      </div>
      <div class="brand-sample">
        <div class="brand">
          <span class="brand-art" data-art="logo" data-saved="{{ $settings?->has_logo ? 1 : 0 }}">
            @if($settings?->has_logo)<img src="{{ $panelBrand->url('logo') }}" alt="">@endif
            <canvas width="100" height="100" hidden></canvas>
            <b>{{ mb_strtoupper(mb_substr($panelBrand->shortName, 0, 1)) }}</b>
          </span>
          <span class="wordmark"><span data-short>{{ $panelBrand->shortName }}</span><small @if(! $panelBrand->organization) hidden @endif>by <b data-org>{{ $panelBrand->organization }}</b></small></span>
        </div>
        <h3 data-product>{{ $panelBrand->name }}</h3>
        <p data-welcome data-default="{{ \App\Services\PanelBrand::WELCOME }}">{{ $settings->welcome ?? \App\Services\PanelBrand::WELCOME }}</p>
        <span class="button">Sign in <span aria-hidden="true">→</span></span>
        <p data-help @if(! $settings?->support_email) hidden @endif>Need help? <span>{{ $settings->support_email ?? '' }}</span></p>
      </div>
    </div>
    <noscript>Enable JavaScript to preview changes before saving.</noscript>
  </section>
</form>
@if($settings)
  <details class="card padded">
    <summary>Restore default branding</summary>
    <form method="post" action="{{ route('branding.reset') }}">
      @csrf @method('DELETE')
      <label class="check"><input type="checkbox" name="confirm" value="1" required>Remove the saved name, colors, images and support details for everyone on this panel.</label>
      <button type="submit">Restore defaults</button>
    </form>
  </details>
@endif
<script src="{{ route('branding.script') }}?v={{ filemtime(public_path('branding.js')) }}" defer></script>
@endsection
