<?php

namespace App\Http\Controllers;

use App\Services\FleetSnapshot;
use DomainException;
use Illuminate\Http\Request;

final class FleetSnapshotController
{
    public function __invoke(Request $request, FleetSnapshot $snapshots)
    {
        $token = $request->header('X-PCP-Snapshot-Token');
        abort_unless($request->isSecure() && is_string($token) && preg_match('/^[a-f0-9]{64}$/D', $token), 404);
        abort_unless($request->isJson(), 415);
        abort_if((int) $request->header('Content-Length') > FleetSnapshot::MAX_BYTES, 413);
        try {
            $snapshots->accept($token, $request->getContent());
        } catch (DomainException) {
            abort(422, 'Invalid fleet snapshot.');
        }

        return response()->noContent(204, ['Cache-Control' => 'private, no-store']);
    }
}
