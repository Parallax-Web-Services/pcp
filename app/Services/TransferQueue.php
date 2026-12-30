<?php

namespace App\Services;

use App\Models\ImportBatch;
use App\Models\SiteArchive;
use Illuminate\Http\UploadedFile;
use Illuminate\Support\Arr;
use RuntimeException;

class TransferQueue
{
    public const MAX_BYTES = 107374182400;
    public const CHUNK = 2097152;

    private function path(string $id, string $suffix): string
    {
        abort_unless(preg_match('/^[a-f0-9]{64}$/D', $id), 404);
        return config('pcp.transfers').'/incoming/'.$id.'.'.$suffix;
    }

    private function locked(string $id, callable $operation): mixed
    {
        $lock = fopen($this->path($id, 'lock'), 'c+b');
        if (! $lock || ! flock($lock, LOCK_EX)) {
            throw new RuntimeException('Could not lock the transfer.');
        }
        try {
            return $operation();
        } finally {
            fclose($lock);
        }
    }

    public function connection(string $server, ?string $domain = null): bool
    {
        if (! filter_var($server, FILTER_VALIDATE_DOMAIN, FILTER_FLAG_HOSTNAME)) {
            return false;
        }
        $path = config('pcp.connections').'/'.$server.'/public.json';
        if (! is_readable($path)) {
            return false;
        }
        $profile = json_decode(file_get_contents($path), true);
        return ($profile['server'] ?? '') === $server && is_array($profile['sites'] ?? null)
            && (! $domain || ! $profile['sites'] || in_array($domain, $profile['sites'], true));
    }

    private function write(string $path, string $contents): void
    {
        $tmp = tempnam(dirname($path), '.new-');
        try {
            if ($tmp === false || file_put_contents($tmp, $contents) !== strlen($contents) || ! rename($tmp, $path)) {
                throw new RuntimeException('Could not save the transfer request.');
            }
        } finally {
            if ($tmp && is_file($tmp)) { unlink($tmp); }
        }
    }

    public function create(string $id, array $spec, ?string $secret = null): string
    {
        return $this->locked($id, function () use ($id, $spec, $secret) {
            $path = $this->path($id, 'meta');
            if (is_file($path)) {
                $prior = json_decode(file_get_contents($path), true, flags: JSON_THROW_ON_ERROR);
                abort_unless(Arr::except($prior, ['createdAt']) === $spec, 409, 'This form already started a different transfer.');
            } else {
                if ($secret !== null) { $this->write($this->path($id, 'secret'), $secret); }
                $this->write($path, json_encode($spec + ['createdAt'=>now()->toIso8601String()], JSON_THROW_ON_ERROR));
            }
            if ($spec['mode'] !== 'backup' && ! is_file($this->statusPath($id))) {
                touch($this->path($id, 'ready'));
            }
            return $id;
        });
    }

    private function statusPath(string $id): string
    {
        return config('pcp.transfers').'/status/'.$id.'.json';
    }

    public function job(string $id): array
    {
        $path = $this->path($id, 'meta');
        abort_unless(is_file($path), 404);
        $spec = json_decode(file_get_contents($path), true, flags: JSON_THROW_ON_ERROR);
        $statusPath = $this->statusPath($id);
        $state = is_file($statusPath) ? json_decode(file_get_contents($statusPath), true, flags: JSON_THROW_ON_ERROR) : [];
        if (($state['phase'] ?? null) === 'failed' && is_file($this->path($id,'retry'))) {
            $state = ['phase'=>'queued', 'message'=>'Retry queued'];
        }
        $uploading = $spec['mode'] === 'backup' && ! is_file($this->path($id, 'ready'));
        return $state + Arr::only($spec, ['destination','source','server','mode','size','createdAt','batch']) + [
            'id'=>$id, 'phase'=>$uploading ? 'uploading' : 'queued',
            'message'=>$uploading ? 'Waiting for backup upload' : 'Queued on the hosting server',
        ];
    }

    public function recent(?string $batch = null): array
    {
        $files = glob(config('pcp.transfers').'/incoming/*.meta') ?: [];
        usort($files, fn ($a, $b) => filemtime($b) <=> filemtime($a));
        $rows = [];
        foreach ($files as $path) {
            $job = $this->job(basename($path, '.meta'));
            if ($batch === null || ($job['batch'] ?? null) === $batch) { $rows[] = $job; }
            if (count($rows) >= ($batch ? 100 : 20)) { break; }
        }
        return $rows;
    }

    public function chunk(string $id, int $offset, UploadedFile $file): array
    {
        return $this->locked($id, function () use ($id, $offset, $file) {
            $job = $this->job($id);
            abort_unless($job['mode'] === 'backup', 409);
            if ($job['phase'] !== 'uploading') {
                abort_if($job['phase'] === 'failed', 409, $job['message']);
                return ['offset'=>$job['size'], 'complete'=>true];
            }
            SiteArchive::checkDestinations([$job['destination']]);
            $bytes = $file->getSize();
            abort_unless($bytes > 0 && $bytes <= self::CHUNK && $offset + $bytes <= $job['size'], 422, 'Invalid upload chunk.');
            $stream = fopen($this->path($id, 'upload'), 'c+b');
            try {
                $size = fstat($stream)['size'];
                if ($offset !== $size) {
                    abort_unless($offset + $bytes <= $size && fseek($stream, $offset) === 0 &&
                        hash('sha256', fread($stream, $bytes)) === hash_file('sha256', $file->getRealPath()), 409, 'Upload offset changed.');
                } else {
                    fseek($stream, 0, SEEK_END);
                    $input = fopen($file->getRealPath(), 'rb');
                    try {
                        if (stream_copy_to_stream($input, $stream) !== $bytes || ! fflush($stream)) {
                            ftruncate($stream, $size);
                            throw new RuntimeException('The hosting server could not save this chunk.');
                        }
                    } finally { fclose($input); }
                    $size += $bytes;
                }
                $complete = $size === $job['size'];
                if ($complete) {
                    fsync($stream);
                    touch($this->path($id, 'ready'));
                }
                return ['offset'=>$offset + $bytes, 'complete'=>$complete];
            } finally { fclose($stream); }
        });
    }

    public static function reviewVersion(ImportBatch $batch): string
    {
        return hash('sha256', json_encode(array_map(fn ($r) => [$r['domain'],ImportBatch::choiceVersion($r)], $batch->document['sites']), JSON_THROW_ON_ERROR));
    }

    public function retry(string $id): void
    {
        $job = $this->job($id);
        if ($job['phase'] === 'queued' || $job['phase'] === 'running') { return; }
        abort_unless($job['phase'] === 'failed' && ($job['retryable'] ?? false), 409, 'There is no captured transfer to resume.');
        if ($job['mode'] !== 'archive') {
            SiteArchive::checkDestinations([$job['destination']]);
        }
        touch($this->path($id,'retry'));
    }

    public function reviewed(ImportBatch $batch, array $row, string $target, ?string $id = null): string
    {
        $server = $batch->document['sourceServer'];
        abort_unless($this->connection($server, $row['domain']), 422, 'This site needs a connected cPanel source.');
        $identity = Arr::only($row,['domain','sourceAccount','documentRoot','filesRoot','sourceAddresses','accountDatabases','aliases']);
        $spec = ['mode'=>$row['decision']['action'], 'server'=>$server,'source'=>$row['domain'],'destination'=>$target,
            'identity'=>$identity,'decision'=>$row['decision'],'batch'=>$batch->getRouteKey()];
        $id ??= hash('sha256', json_encode($spec, JSON_THROW_ON_ERROR));
        while (is_file($this->path($id,'meta'))) {
            $job = $this->job($id);
            if ($job['phase'] !== 'failed') { return $this->create($id, $spec); }
            if ($job['retryable'] ?? false) { $this->retry($id); return $id; }
            $id = hash('sha256', $id.'/retry');
        }
        return $this->create($id, $spec);
    }
}
