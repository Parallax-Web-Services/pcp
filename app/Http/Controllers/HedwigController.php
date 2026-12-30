<?php

namespace App\Http\Controllers;

use App\Services\HedwigDns;
use App\Services\HedwigStatus;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Crypt;
use Illuminate\Support\Facades\DB;

class HedwigController
{
    public function stylesheet()
    {
        return response()->file(public_path('hedwig.css'), ['Content-Type' => 'text/css; charset=UTF-8']);
    }

    private function log()
    {
        return DB::table('hedwig_events')->where('host', config('hedwig.host'))
            ->where('at', '>=', (time() - 30 * 86400) * 1000000);
    }

    public function index(HedwigStatus $status, HedwigDns $dns)
    {
        $sample = $status->read();
        $records = $dns->check();
        $first = intdiv(time(), 3600) - 23;
        $hours = array_fill($first, 24, ['sent' => 0, 'deferred' => 0, 'bounced' => 0, 'rejected' => 0, 'expired' => 0]);
        $counts = $this->log()->where('at', '>=', $first * 3600000000)
            ->selectRaw('CAST(at / 3600000000 AS INTEGER) as hour, kind, COUNT(*) as total')
            ->groupBy('hour', 'kind')->get();
        foreach ($counts as $row) {
            if (isset($hours[$row->hour][$row->kind])) {
                $hours[$row->hour][$row->kind] = $row->total;
            }
        }
        $recent = $this->log()->latest('at')->latest('id')->limit(5)->get();

        return view('hedwig.index', compact('sample', 'records', 'hours', 'recent'));
    }

    public function refresh(HedwigDns $dns)
    {
        $dns->check(true);

        return to_route('hedwig.index')->with('status', 'HEDWIG DNS checks refreshed.');
    }

    public function search(Request $request)
    {
        // Keep exact addresses out of access logs, URLs, flashed form input and plain session data.
        $input = $request->post('query');
        $term = is_string($input) ? trim($input, " \r\n\t<>") : '';
        if ($term === '') {
            return to_route('hedwig.events');
        }
        if (strlen($term) > 254 || !preg_match('/^[A-Za-z0-9@+._%\x27-]+$/D', $term)) {
            return to_route('hedwig.events')->withErrors(['query' => 'Enter an exact email address, domain, queue ID or Message-ID.']);
        }
        $token = bin2hex(random_bytes(12));
        $request->session()->put('hedwig.lookup', ['token' => $token, 'term' => Crypt::encryptString($term)]);

        return to_route('hedwig.events', ['lookup' => $token]);
    }

    public function events(Request $request)
    {
        $filter = $request->query('kind', '');
        $period = $request->query('period', '720');
        abort_unless(is_string($filter) && ($filter === '' || isset(HedwigStatus::KINDS[$filter]))
            && in_array($period, ['1', '24', '168', '720'], true), 422);

        $query = $this->log()->where('at', '>=', (time() - (int) $period * 3600) * 1000000);
        $lookup = $request->query('lookup');
        if ($lookup !== null) {
            $saved = $request->session()->get('hedwig.lookup');
            if (!$saved || $saved['token'] !== $lookup) {
                return to_route('hedwig.events')->withErrors(['query' => 'Search expired. Run your search again.']);
            }
            // Search the whole queue so a Message-ID includes subsequent delivery attempts.
            $term = Crypt::decryptString($saved['term']);
            $address = str_contains($term, '@');
            $match = $this->log()->where(function ($query) use ($term, $address) {
                if ($address) {
                    $key = HedwigStatus::lookup($term);
                    $query->where('sender_hash', $key)->orWhere('recipient_hash', $key)->orWhere('message', $term);
                } else {
                    $query->where('queue', $term)->orWhere('sender_domain', strtolower($term))
                        ->orWhere('recipient_domain', strtolower($term))->orWhere('relay', strtolower($term));
                }
            });
            $query->whereIn('queue', $match->select('queue'));
        }
        if ($filter !== '') {
            $query->where('kind', $filter);
        }
        $query->latest('at')->latest('id');
        if ($request->routeIs('hedwig.export')) {
            return response()->streamDownload(function () use ($query) {
                $file = fopen('php://output', 'w');
                $columns = ['at_utc', 'queue', 'kind', 'message', 'sender_domain', 'recipient_domain',
                    'relay', 'code', 'dsn', 'reason', 'delay_ms', 'size'];
                fputcsv($file, $columns, escape: '');
                foreach ($query->cursor() as $event) {
                    $row = [gmdate('Y-m-d H:i:s', intdiv($event->at, 1000000)).'.'.sprintf('%06d', $event->at % 1000000)];
                    foreach (array_slice($columns, 1) as $key) {
                        $value = (string) $event->$key;
                        $row[] = preg_match('/^[=+@-]/', $value) ? "'".$value : $value;
                    }
                    fputcsv($file, $row, escape: '');
                }
                fclose($file);
            }, 'hedwig-events.csv', ['Content-Type' => 'text/csv; charset=UTF-8']);
        }
        $events = $query->paginate(30)->appends(compact('lookup') + ['kind' => $filter, 'period' => $period]);

        return view('hedwig.events', compact('events', 'filter', 'period', 'lookup'));
    }

    public function message(string $queue)
    {
        $events = $this->log()->where('queue', $queue)->orderBy('at')->orderBy('id')->get();
        abort_if($events->isEmpty(), 404);

        return view('hedwig.message', compact('queue', 'events'));
    }
}
