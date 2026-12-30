<?php

namespace App\Http\Controllers;

use App\Services\Hosting;
use App\Services\NativeHosting;
use App\Services\SiteDomains;
use DomainException;
use Illuminate\Http\Request;
use Illuminate\Support\Str;
use Symfony\Component\HttpFoundation\HeaderUtils;

class FileController
{
    public function __construct(private Hosting $host, private NativeHosting $native, private SiteDomains $names) {}

    private function site(Request $request, string $domain): array
    {
        $domain = $this->host->domain($domain);
        abort_unless(! $this->native->enabled() && $request->user()->canManageFiles($domain), 404);
        $state = $this->host->receipt($domain);
        abort_unless($state && ($state['domain'] ?? $domain) === $domain, 404);

        return [$domain, $state];
    }

    private function files(string $domain, string $op, string $path, string $release, array $fields = []): array
    {
        return $this->host->request('files', $domain, ['file' => compact('op', 'path', 'release') + $fields]);
    }

    public function index(Request $request, string $domain)
    {
        [$domain, $state] = $this->site($request, $domain);
        $release = $state['active'] ?? 'empty';
        $tool = $request->query('tool', 'list');
        $path = $request->query('path') ?? '';
        $query = $request->query('q') ?? '';
        $page = max(1, $request->integer('page', 1));
        abort_unless(in_array($tool, ['list', 'edit', 'download', 'create', 'mkdir', 'upload', 'move', 'copy', 'delete'], true)
            && is_string($path) && strlen($path) <= 1024 && is_string($query) && mb_strlen($query) <= 128, 400);
        $folder = in_array($tool, ['edit', 'download', 'move', 'copy', 'delete'], true)
            ? (str_contains($path, '/') ? Str::beforeLast($path, '/') : '') : $path;
        $text = '';
        $listing = null;
        try {
            if ($tool === 'list') {
                $listing = $this->files($domain, 'list', $path, $release, compact('query', 'page'));
                if (! isset($listing['items'], $listing['total'], $listing['pageSize'])) {
                    throw new DomainException('Update the hosting service to enable file management.');
                }
            } elseif (in_array($tool, ['edit', 'download'], true)) {
                $result = $this->files($domain, 'read', $path, $release);
                $text = isset($result['data']) ? base64_decode($result['data'], true) : false;
                if ($text === false) {
                    throw new DomainException('Unable to read the file.');
                }
                if ($tool === 'download') {
                    $name = basename($path);
                    return response($text, 200, [
                        'Content-Type' => 'application/octet-stream',
                        'Content-Disposition' => HeaderUtils::makeDisposition('attachment', $name,
                            preg_replace('/[^a-zA-Z0-9._-]/', '_', $name)),
                    ]);
                }
                if (strlen($text) > 262144 || ! mb_check_encoding($text, 'UTF-8') || str_contains($text, "\0")) {
                    throw new DomainException('The editor accepts UTF-8 text up to 256 KiB. Download this file instead.');
                }
            }
        } catch (DomainException $error) {
            return ($tool === 'list' ? to_route('sites.show', $domain)
                : to_route('sites.files', ['domain' => $domain, 'path' => $folder]))->withErrors(['files' => $error->getMessage()]);
        }

        $primary = $this->names->group($domain)['primary'];

        return view('files', compact('domain', 'primary', 'state', 'release', 'tool', 'path', 'folder', 'listing', 'text', 'query', 'page'));
    }

    public function update(Request $request, string $domain)
    {
        [$domain] = $this->site($request, $domain);
        $op = $request->input('op');
        $release = $request->input('release');
        $path = $request->input('path') ?? '';
        abort_unless(is_string($path) && strlen($path) <= 1024 && is_string($release)
            && preg_match('/\A(?:empty|[a-f0-9]{40}|[a-f0-9]{64})\z/', $release)
            && in_array($op, ['create', 'save', 'upload', 'mkdir', 'delete', 'move', 'copy'], true), 400);

        $creating = in_array($op, ['create', 'upload', 'mkdir'], true);
        $folder = $creating ? $path : (str_contains($path, '/') ? Str::beforeLast($path, '/') : '');
        $fields = [];
        try {
            if ($creating) {
                $name = $request->input('name');
                if ($op === 'upload') {
                    $file = $request->file('upload');
                    if (! $file instanceof \Illuminate\Http\UploadedFile || ! $file->isValid() || $file->getSize() > 4194304) {
                        throw new DomainException('Choose a file up to 4 MiB.');
                    }
                    $name = $file->getClientOriginalName();
                    $fields['data'] = base64_encode($file->get());
                }
                if (! is_string($name) || $name === '' || str_contains($name, '/') || str_contains($name, '\\')) {
                    throw new DomainException('Enter a single file or folder name.');
                }
                $path = ($folder === '' ? '' : $folder.'/').$name;
            }
            if ($op === 'save' || $op === 'create') {
                abort_unless($request->exists('file_text'), 400);
                $text = $request->input('file_text') ?? '';
                if (! is_string($text) || strlen($text) > 262144 || ! mb_check_encoding($text, 'UTF-8')) {
                    throw new DomainException('Use UTF-8 text up to 256 KiB.');
                }
                $fields['data'] = base64_encode($text);
            }
            if ($op === 'move' || $op === 'copy') {
                $fields['destination'] = $request->input('destination');
                if (! is_string($fields['destination']) || strlen($fields['destination']) > 1024) {
                    throw new DomainException('Enter a destination path.');
                }
            }
            if ($op === 'delete' && $request->input('confirm') !== 'delete') {
                throw new DomainException('Confirm the deletion first.');
            }
            $result = $this->files($domain, $op, $path, $release, $fields);
            if (! isset($result['release'])) {
                throw new DomainException('The host did not confirm publication. Check the active release.');
            }
        } catch (DomainException $error) {
            // Never put source code, uploaded bytes or credentials in the session.
            return response()->view('files-error', [
                'domain' => $domain, 'primary' => $this->names->group($domain)['primary'], 'message' => $error->getMessage(),
                'text' => isset($text) && is_string($text) ? $text : null,
            ], 409);
        }

        if (isset($fields['destination'])) {
            $target = $fields['destination'];
            $folder = str_contains($target, '/') ? Str::beforeLast($target, '/') : '';
        }

        return to_route('sites.files', ['domain' => $domain, 'path' => $folder])
            ->with('status', 'Published release '.substr($result['release'], 0, 12).'.');
    }
}
