@if($event->sender_domain)<div>From {{ substr($event->sender_hash, 0, 8) }}…&#64;{{ $event->sender_domain }}</div>@endif
@if($event->recipient_domain)<div>To {{ substr($event->recipient_hash, 0, 8) }}…&#64;{{ $event->recipient_domain }}</div>@endif
@if(!$event->sender_domain && !$event->recipient_domain){{ $event->message ?? '—' }}@endif
