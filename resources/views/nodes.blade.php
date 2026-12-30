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
        <thead><tr><th scope="col">Hostname</th><th scope="col">Public addresses</th><th scope="col">Routing</th>@unless($follower)<th scope="col">Directory</th>@endunless</tr></thead>
        <tbody>
        @foreach($nodes as $hostname => $ips)
          <tr>
            <td><strong>{{ $hostname }}</strong> @if($local === $hostname)<span class="pill live">This node</span>@endif</td>
            <td data-label="Public addresses"><span class="mono">{{ implode(', ', $ips) }}</span></td>
            <td data-label="Routing">{{ max(array_intersect_key($shared, array_flip($ips))) > 1 ? 'Shared IP' : 'Unique IP' }}</td>
            @unless($follower)
            <td>
              <details>
                <summary>Manage</summary>
                <form method="post" action="{{ route('nodes.save') }}">
                  @csrf
                  <input type="hidden" name="hostname" value="{{ $hostname }}">
                  <label for="ips-{{ $loop->index }}">Public addresses</label>
                  <input id="ips-{{ $loop->index }}" name="addresses" value="{{ implode(', ', $ips) }}" required maxlength="512">
                  <button>Save addresses</button>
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
  @unless($follower)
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
        <button class="primary">Register hostname</button>
      </form>
    </section>
  @endunless
@endif
@endsection
