<?php

namespace App\Http\Controllers;

use App\Models\ImportBatch;
use App\Models\Site;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Symfony\Component\Process\Process;
use ZipArchive;

class ImportController
{
    public function index()
    {
        return view('imports', ['batches' => ImportBatch::orderByDesc('created_at')->limit(30)->get()]);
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
        $batch = ImportBatch::firstOrCreate(['fingerprint' => $result['fingerprint']], ['document' => $result['document']]);

        return to_route('imports.show', $batch);
    }

    public function show(ImportBatch $batch)
    {
        return view('review', compact('batch'));
    }

    public function checklist(ImportBatch $batch, string $domain)
    {
        $row = collect($batch->document['sites'])->firstWhere('domain', $domain);
        abort_unless($row, 404);

        return view('checklist', ['batch' => $batch, 'domain' => $domain, 'checks' => $batch->checksFor($row)]);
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
            foreach (array_chunk($batch->document['sites'], 100) as $rows) {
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
        $files = ['tools/cpanel-domains.sh', 'tools/parachute-manifest.py', 'tools/parachute-pack.py',
            'panel/__init__.py', 'panel/package.py', 'panel/parachute.py', 'panel/migration-checks.json'];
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
