<?php

namespace App\Http\Controllers;

use App\Services\HedwigStatus;
use App\Services\HedwigDomains;
use Illuminate\Http\Request;
use Throwable;

final class HedwigIngestController
{
    public function __invoke(Request $request, HedwigStatus $status, HedwigDomains $domains)
    {
        // No operator cookie or browser form can authorize a collector.
        $key = trim((string) @file_get_contents(config('hedwig.key_file'), false, null, 0, 128));
        abort_unless(preg_match('/^[a-f0-9]{64}$/D', $key), 404);
        abort_unless($request->header('Content-Type') === 'application/octet-stream', 415);
        $body = $request->getContent();
        abort_if(strlen($body) > 4 * 1024 * 1024, 413);
        abort_unless(hash_equals(hash_hmac('sha256', $body, $key), (string) $request->header('X-Hedwig-Signature')), 403);

        try {
            // Ingest checks host and freshness, rejects older snapshots and deduplicates events.
            $data = json_decode($body, true, 6, JSON_THROW_ON_ERROR);
            $status->ingest($data);
            $pending = $domains->exchange($data['dkim'] ?? []);
        } catch (Throwable) {
            return response('', 422);
        }

        return response()->noContent(204, ['X-Hedwig-Keys' => $pending]);
    }
}
