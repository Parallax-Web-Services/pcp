@extends('layout')
@section('title', 'Files · '.$primary)
@section('body')
@php
  $url = fn ($location, $action = 'list', $extra = []) => route('sites.files',
      ['domain' => $domain, 'path' => $location, 'tool' => $action] + $extra);
  $titles = ['create' => 'New file', 'mkdir' => 'New folder', 'upload' => 'Upload file', 'move' => 'Rename or move',
             'copy' => 'Copy file', 'delete' => 'Delete item', 'edit' => 'Edit file'];
  $crumbs = $folder === '' ? [] : explode('/', $folder);
  $empty = $release === 'empty';
@endphp
<div class="files">
  <a class="back" href="{{ route('sites.show', $primary) }}">← {{ $primary }}</a>
  <div class="heading">
    <h1>File manager</h1>
    @if($tool === 'list')
      <div class="file-tools">
        <a class="button" href="{{ $url($folder, 'create') }}"><x-icon name="new-file"/>New file</a>
        @unless($empty)
          <a class="button" href="{{ $url($folder, 'mkdir') }}"><x-icon name="folder"/>New folder</a>
        @endunless
        <a class="button primary" href="{{ $url($folder, 'upload') }}"><x-icon name="upload"/>Upload</a>
      </div>
    @endif
  </div>
  <div class="file-context">
    <nav aria-label="Folder path">
      <x-icon name="folder"/>
      <a href="{{ $url('') }}">{{ $state['webroot'] }}</a>
      @foreach($crumbs as $part)
        <span aria-hidden="true">/</span>
        <a href="{{ $url(implode('/', array_slice($crumbs, 0, $loop->iteration))) }}">{{ $part }}</a>
      @endforeach
    </nav>
    @unless($empty)
      <a class="file-version" href="{{ route('sites.show', [$primary, 'tab' => 'deployments']) }}">Active release <code>{{ substr($release, 0, 12) }}</code></a>
    @endunless
  </div>
  @if($tool === 'list')
    <section class="card">
      <div class="toolbar">
        <h2>{{ $listing['total'] }} {{ $query !== '' ? Str::plural('match', $listing['total']) : Str::plural('item', $listing['total']) }}</h2>
        @unless($empty)
          <form class="search" method="get" action="{{ route('sites.files', $domain) }}" role="search">
            <input type="hidden" name="path" value="{{ $folder }}">
            <input type="search" aria-label="Search this folder" placeholder="Search this folder" name="q" value="{{ $query }}" maxlength="128">
            <button>Search</button>
            @if($query !== '')<a href="{{ $url($folder) }}">Clear</a>@endif
          </form>
        @endunless
      </div>
      @if($listing['items'])
        <table class="file-list">
          <thead><tr><th>Name</th><th>Size</th><th>Modified (UTC)</th><th>Actions</th></tr></thead>
          <tbody>
          @foreach($listing['items'] as $item)
            @php
              $entry = ($folder === '' ? '' : $folder.'/').$item['name'];
              $dir = $item['folder'];
              $editable = !$dir && $item['bytes'] <= 262144 && !preg_match('/\.(png|jpe?g|webp|ico|woff2?|ttf|pdf|zip|gz|gif|mp[34]|avif)$/i', $entry);
              $download = !$dir && $item['bytes'] <= 8388608;
            @endphp
            <tr>
              <td>
                <div class="file-name">
                  <x-icon :name="$dir ? 'folder' : 'file'"/>
                  @if($dir || $editable || $download)
                    <a href="{{ $url($entry, $dir ? 'list' : ($editable ? 'edit' : 'download')) }}">{{ $item['name'] }}</a>
                  @else
                    <span>{{ $item['name'] }}</span>
                  @endif
                </div>
              </td>
              <td>{{ $dir ? 'Folder' : Number::fileSize($item['bytes'], precision: 1) }}</td>
              <td>{{ gmdate('Y-m-d H:i', $item['modified']) }}</td>
              <td>
                <div class="file-actions">
                  @if($download)<a href="{{ $url($entry, 'download') }}" title="Download {{ $item['name'] }}" aria-label="Download {{ $item['name'] }}"><x-icon name="download"/></a>@endif
                  <details>
                    <summary aria-label="Actions for {{ $item['name'] }}">Actions <x-icon name="down"/></summary>
                    <div>
                      @if($editable)<a href="{{ $url($entry, 'edit') }}">Edit text</a>@endif
                      @if($download)<a href="{{ $url($entry, 'copy') }}">Copy</a>@endif
                      <a href="{{ $url($entry, 'move') }}">Rename or move</a>
                      <a class="file-danger" href="{{ $url($entry, 'delete') }}">Delete</a>
                    </div>
                  </details>
                </div>
              </td>
            </tr>
          @endforeach
          </tbody>
        </table>
      @else
        <p class="empty">{{ $empty ? 'Start your first release by creating or uploading index.html or index.php.' : ($query !== '' ? 'No matching files or folders.' : 'This folder is empty.') }}</p>
      @endif
      @if($page > 1 || $listing['total'] > $listing['pageSize'])
        <div class="toolbar">
          @if($page > 1)<a href="{{ $url($folder, 'list', ['q' => $query, 'page' => $page-1]) }}">← Previous</a>@endif
          <span>Page {{ $page }}</span>
          @if($page * $listing['pageSize'] < $listing['total'])<a href="{{ $url($folder, 'list', ['q' => $query, 'page' => $page+1]) }}">Next →</a>@endif
        </div>
      @endif
      <p class="foot">Changes publish a new release. You can switch back in <a href="{{ route('sites.show', [$primary, 'tab' => 'deployments']) }}">Site releases</a>. Hidden files, protected configuration, links and shared uploads are excluded.</p>
    </section>
  @else
    <form class="card padded file-form" method="post" action="{{ route('sites.files.update', $domain) }}" enctype="multipart/form-data">
      @csrf
      <input type="hidden" name="op" value="{{ $tool === 'edit' ? 'save' : $tool }}">
      <input type="hidden" name="path" value="{{ $path }}">
      <input type="hidden" name="release" value="{{ $release }}">
      <h2>{{ $titles[$tool] }}</h2>
      @if(in_array($tool, ['create', 'mkdir'], true))
        <label for="name">{{ $tool === 'create' ? 'File' : 'Folder' }} name</label>
        <input id="name" name="name" required maxlength="255" autocomplete="off" value="{{ $empty ? 'index.html' : '' }}">
      @elseif($tool === 'upload')
        <label for="upload">Choose a file up to 4 MiB</label>
        <input id="upload" type="file" name="upload" required>
        <p class="hint">{{ $empty ? 'Choose index.html or index.php for the first release.' : 'Choose a new filename. Uploads never replace an existing entry.' }}</p>
      @else
        <p class="file-path"><code>{{ $path }}</code></p>
      @endif
      @if(in_array($tool, ['edit', 'create'], true))
        <label for="file_text">Contents <span class="muted"> · UTF-8 text up to 256 KiB</span></label>
        <textarea class="plan-json mono" id="file_text" name="file_text" autocomplete="off" spellcheck="false" autocapitalize="off" wrap="off">
{{ $text }}</textarea>
      @elseif(in_array($tool, ['move', 'copy'], true))
        <label for="destination">New path relative to {{ $state['webroot'] }}/</label>
        <input name="destination" id="destination" value="{{ $path }}" required maxlength="1024" autocomplete="off">
        <p class="hint">Enter the folder path and new name. The destination folder must already exist.</p>
      @elseif($tool === 'delete')
        <label class="check"><input type="checkbox" name="confirm" value="delete" required> Remove this file or empty folder from the next release.</label>
      @endif
      <p class="hint">Publishing immediately switches this site to the new release.</p>
      <div class="file-tools">
        <button class="{{ $tool === 'delete' ? 'file-danger' : 'primary' }}">{{ match($tool) {
          'delete' => 'Delete and publish', 'upload' => 'Upload and publish', 'mkdir' => 'Create folder and publish',
          'move' => 'Move and publish', 'copy' => 'Copy and publish', default => 'Save and publish'
        } }}</button>
        <a class="button" href="{{ $url($folder) }}">Cancel</a>
      </div>
    </form>
  @endif
</div>
@endsection
