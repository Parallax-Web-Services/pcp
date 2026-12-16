@extends('layout')
@section('title', 'Clients · Parallax CP')
@section('body')
<div class="heading">
  <h1>Clients <small>{{ $clients->count() }}</small></h1>
  <a class="button primary" href="{{ route('clients.create') }}">Add client</a>
</div>
<section class="card directory client-directory" aria-label="Client accounts">
  @if($clients->count())
    <div class="scroll"><table>
      <thead><tr><th>Client</th><th>Username</th><th>Hosting</th><th>Infinity Builder</th><th>Account</th></tr></thead>
      <tbody>
      @foreach($clients as $client)
        <tr>
          <td><a class="domain" href="{{ route('clients.edit', $client) }}">{{ $client->name }}</a></td>
          <td data-label="Username"><span class="mono">{{ $client->user->username }}</span></td>
          <td data-label="Hosting">{{ count($client->hosting) }}</td>
          <td data-label="Infinity Builder">{{ count($client->builders) }}</td>
          <td data-label="Account"><span class="pill {{ $client->status() === 'Active' ? 'live' : '' }}">{{ $client->status() }}</span></td>
        </tr>
      @endforeach
      </tbody>
    </table></div>
  @else
    <div class="empty client-empty">
      <svg width="50" height="50" viewBox="0 0 32 32" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
        <circle cx="12" cy="10" r="5"/><path d="M3 26v-2a8 8 0 0 1 8-8h2a8 8 0 0 1 8 8v2M21 5a5 5 0 0 1 0 10M23 17a8 8 0 0 1 6 8v1"/>
      </svg>
      <h2>Give clients their own sign-in</h2>
      <p>Choose which sites each client can manage. You can grant hosting access and Infinity Builder publishing separately.</p>
      <a href="{{ route('clients.create') }}">Create your first client account →</a>
    </div>
  @endif
</section>
@endsection
