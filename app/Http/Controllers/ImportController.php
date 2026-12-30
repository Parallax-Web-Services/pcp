<?php

namespace App\Http\Controllers;

use App\Models\ImportBatch;
use App\Models\Site;
use App\Models\SiteArchive;
use App\Services\TransferQueue;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\ValidationException;
use Symfony\Component\Process\Process;
use ZipArchive;

class ImportController
{
    public function index(TransferQueue $queue)
    {
        return view('imports', ['batches' => ImportBatch::orderByDesc('created_at')->limit(30)->get(), 'jobs' => $queue->recent()]);
    }

    public function store(Request $request)
    {
        $request->validate(['inventory' => 'required|file|max:4096', 'kind' => 'required|in:parachute,forge,whm,cpanel-domains,plesk']);
        $process = new Process(['/usr/bin/python3', '-I', base_path('panel/parachute.py'), $request->input('kind')]);
        $process->setInput($request->file('inventory')->getContent())->run();
        if (! $process->isSuccessful()) {
            $message = $process->getExitCode() === 2 ? trim($process->getErrorOutput()) : 'The inventory could not be read.';

            return to_route('imports.index')->withErrors(['inventory' => $message]);
        }
        $result = json_decode($process->getOutput(), true, flags: JSON_THROW_ON_ERROR);
        $batch = DB::transaction(function () use ($result) {
            $batch = ImportBatch::firstOrCreate(['fingerprint' => $result['fingerprint']], ['document' => $result['document']]);
            if (! $batch->wasRecentlyCreated && isset($result['document']['sourceServer'])) {
                $batch = ImportBatch::lockForUpdate()->findOrFail($batch->id);
                $batch->refreshInventory($result['document']);
            }
            return $batch;
        }, 3);

        return to_route('imports.show', $batch);
    }

    public function show(Request $request, ImportBatch $batch, TransferQueue $queue)
    {
        if (! isset($batch->document['sourceServer'])) {
            $deleted = SiteArchive::onlyTrashed()->pluck('domain');
            return view('review', compact('batch', 'deleted'));
        }
        $rows = collect($batch->document['sites']);
        $counts = $rows->countBy('decision.action');
        $row = $request->filled('site') ? $batch->siteRow($request->string('site')->toString()) : $rows->firstWhere('decision.action', 'review');
        $position = $row ? $rows->search(fn ($item) => $item['domain'] === $row['domain']) : null;

        $server = $batch->document['sourceServer'];
        $connected = $queue->connection($server) && $rows->whereIn('decision.action', ['migrate','archive'])
            ->every(fn ($site) => $queue->connection($server, $site['domain']));
        $jobs = $queue->recent($batch->getRouteKey());
        $siteConnected = $queue->connection($server, $row['domain'] ?? null);
        return view('review-cpanel', compact('batch', 'rows', 'row', 'position', 'counts','connected','jobs','siteConnected'));
    }

    public function saveDecision(Request $request, ImportBatch $batch, string $domain)
    {
        abort_unless(isset($batch->document['sourceServer']), 404);
        $data = $request->validate(['action' => 'required|in:review,migrate,skip,archive',
            'databaseMode' => 'required|in:auto,none,selected', 'databases' => 'sometimes|array|max:512',
            'databases.*' => 'string|max:64|distinct', 'version' => 'required|string|size:64']);
        $updated = DB::transaction(function () use ($batch, $domain, $data) {
            $batch = ImportBatch::lockForUpdate()->findOrFail($batch->id);
            $batch->updateRow($domain, function ($row) use ($batch, $data) {
                abort_unless(hash_equals(ImportBatch::choiceVersion($row), $data['version']), 409, 'The review changed. Reload this site and try again.');
                if (in_array($data['action'], ['review','skip'], true)) {
                    $data['databaseMode'] = 'auto';
                }
                $dbs = $data['databaseMode'] === 'selected' ? ($data['databases'] ?? []) : [];
                if ($data['databaseMode'] === 'selected' && (! $dbs || array_diff($dbs, $row['accountDatabases'] ?? []) ||
                    ($data['action'] === 'migrate' && count($dbs) > 1))) {
                    throw \Illuminate\Validation\ValidationException::withMessages(['databases' => 'Choose databases owned by this account. A migration supports one database.']);
                }
                sort($dbs);
                $choice = ['action' => $data['action'], 'databaseMode' => $data['databaseMode'], 'databases' => $dbs];
                if ($row['decision']['action'] !== $choice['action']) {
                    $batch->applied_at = null;
                }
                $row['decision'] = $choice;
                return $row;
            });
            return $batch;
        }, 3);
        $rows = collect($updated->document['sites']);
        $index = $rows->search(fn ($row) => $row['domain'] === $domain);
        $next = $rows->slice($index + 1)->concat($rows->take($index + 1))->firstWhere('decision.action', 'review');
        return to_route('imports.show', $next ? [$batch, 'site' => $next['domain']] : [$batch])
            ->with('status', 'Saved the decision for '.$domain.'.');
    }

    public function refreshDns(Request $request, ImportBatch $batch, string $domain)
    {
        abort_unless(isset($batch->document['sourceServer']), 404);
        $original = $batch->siteRow($domain);
        $process = new Process(['/usr/bin/python3', '-I', base_path('panel/dns_review.py')]);
        try {
            $process->setTimeout(35)->setInput(json_encode([$original], JSON_THROW_ON_ERROR))->run();
        } catch (\Symfony\Component\Process\Exception\ProcessTimedOutException $error) {
            return $this->dnsFailure($request, $batch, $domain, 'The DNS lookup timed out. Try again.');
        }
        if (! $process->isSuccessful()) {
            return $this->dnsFailure($request, $batch, $domain, 'The DNS lookup could not finish. Your last observation is still available.');
        }
        $dns = json_decode($process->getOutput(), true, flags: JSON_THROW_ON_ERROR)[$domain];
        DB::transaction(function () use ($batch, $domain, $dns, $original) {
            $batch = ImportBatch::lockForUpdate()->findOrFail($batch->id);
            $batch->updateRow($domain, function ($row) use ($dns, $original) {
                abort_unless(ImportBatch::siteIdentity($row) === ImportBatch::siteIdentity($original), 409, 'The source inventory changed.');
                if (! isset($row['dns']) || strtotime($dns['checkedAt']) >= strtotime($row['dns']['checkedAt'])) {
                    $row['dns'] = $dns;
                }
                return $row;
            });
        }, 3);
        if ($request->expectsJson()) {
            $row = $batch->refresh()->siteRow($domain);
            return response()->json(['html' => view('partials.review-dns', compact('row'))->render()]);
        }
        return to_route('imports.show', [$batch, 'site' => $domain])->with('status', 'Refreshed public DNS for '.$domain.'.');
    }

    private function dnsFailure(Request $request, ImportBatch $batch, string $domain, string $message)
    {
        return $request->expectsJson() ? response()->json(['message' => $message], 503)
            : to_route('imports.show', [$batch, 'site' => $domain])->withErrors(['dns' => $message]);
    }

    public function checklist(ImportBatch $batch, string $domain)
    {
        $row = collect($batch->document['sites'])->firstWhere('domain', $domain);
        abort_unless($row, 404);

        return view('checklist', ['batch' => $batch, 'domain' => $domain, 'checks' => $batch->checksFor($row),
            'deleted' => SiteArchive::onlyTrashed()->where('domain', $domain)->exists()]);
    }

    public function saveChecklist(Request $request, ImportBatch $batch, string $domain)
    {
        $selected = $request->validate(['verified' => 'sometimes|array|max:64', 'verified.*' => 'string|max:48|distinct'])['verified'] ?? [];
        DB::transaction(function () use ($batch, $domain, $selected) {
            $batch->refresh();
            $row = collect($batch->document['sites'])->firstWhere('domain', $domain);
            abort_unless($row, 404);
            abort_if(array_diff($selected, array_column($batch->checksFor($row), 'id')), 400);
            $progress = $batch->reviewed_checks;
            $progress[$domain] = array_values($selected);
            $batch->reviewed_checks = $progress;
            $batch->save();
        }, 3);

        return to_route('imports.checklist', [$batch, $domain])->with('status', 'Checklist saved.');
    }

    public function apply(ImportBatch $batch)
    {
        DB::transaction(function () use ($batch) {
            $batch->refresh();
            if ($batch->applied_at) {
                return;
            }
            $rows = $batch->document['sites'];
            if (isset($batch->document['sourceServer'])) {
                $rows = array_filter($rows, fn ($row) => $row['decision']['action'] === 'migrate');
                if (! $rows) {
                    return;
                }
            }
            // Imports must not attach a manually linked public name to a second site.
            $linked = DB::table('site_domains')->pluck('site', 'hostname');
            foreach ($rows as $row) {
                foreach ($row['aliases'] as $name) {
                    if (isset($linked[$name]) && $linked[$name] !== $row['domain']) {
                        throw ValidationException::withMessages(['destination' => "$name already belongs to another site."]);
                    }
                }
            }
            foreach (array_chunk($rows, 100) as $rows) {
                SiteArchive::checkDestinations(array_column($rows, 'domain'));
                $sites = array_map(fn ($row) => [
                    'domain' => $row['domain'], 'aliases' => json_encode($row['aliases'], JSON_THROW_ON_ERROR),
                    'requested_php' => $row['phpVersion'] ?? '', 'latest_import_id' => $batch->id, 'updated_at' => now(),
                ], $rows);
                Site::upsert($sites, ['domain'], ['aliases', 'requested_php', 'latest_import_id', 'updated_at']);
            }
            $batch->applied_at = now();
            $batch->save();
        }, 3);

        return to_route('imports.show', $batch);
    }

    public function download(ImportBatch $batch)
    {
        $document = $batch->document;
        foreach ($document['sites'] as &$row) {
            $row['checklist'] = $batch->checksFor($row);
        }
        unset($row);

        return response()->json($document, options: JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES)
            ->header('Content-Disposition', 'attachment; filename="parachute-pcp-migration.json"');
    }

    public function toolkit()
    {
        $files = ['tools/cpanel-domains.sh', 'tools/cpanel-inventory.pl', 'tools/parachute-manifest.py', 'tools/parachute-pack.py',
            'tools/parachute-batch.py', 'tools/parachute-transfer.py', 'host/cpanel.py', 'host/sitearchive.py',
            'host/siteconfig.py', 'host/wordpress-config.php',
            'panel/__init__.py', 'panel/package.py', 'panel/parachute.py', 'panel/cpanel_review.py', 'panel/dns_review.py', 'panel/migration-checks.json'];
        $path = tempnam(storage_path('framework/cache'), 'parachute-');
        $zip = new ZipArchive;
        try {
            if ($zip->open($path, ZipArchive::OVERWRITE) !== true) {
                throw new \RuntimeException('Could not create the toolkit.');
            }
            foreach ($files as $file) {
                $zip->addFile(base_path($file), $file);
            }
            if (! $zip->close()) {
                throw new \RuntimeException('Could not finish the toolkit.');
            }

            return response()->download($path, 'parachute-migration-tools.zip')->deleteFileAfterSend();
        } catch (\Throwable $e) {
            @unlink($path);
            throw $e;
        }
    }
}
