<?php

namespace App\Services;

use DomainException;
use JsonException;

/** A worker-owned allowlist. Only the local CLI can register or remove a connection. */
final readonly class SshProfile
{
    public function __construct(
        public string $label,
        public string $alias,
        public array $services = [],
        public array $applications = [],
        public ?string $revision = null,
    ) {
        self::validateLabel($label);
        if (! SshHealth::validAlias($alias)) {
            throw new DomainException('Specify one OpenSSH configuration alias.');
        }
        if (count($services) + count($applications) > 16 || ! array_is_list($services)) {
            throw new DomainException('Use at most 16 optional checks per connection.');
        }
        foreach ($services as $unit) {
            if (! is_string($unit) || ! SshHealth::validUnit($unit)) {
                throw new DomainException('Use a service name such as nginx.service.');
            }
        }
        if (count(array_unique($services)) !== count($services)) {
            throw new DomainException('List each service once.');
        }
        foreach ($applications as $name => $endpoint) {
            self::validateLabel((string) $name);
            if (! is_string($endpoint) || ! SshHealth::validEndpoint($endpoint)) {
                throw new DomainException('Use a local port and a plain health path such as 8080/health.');
            }
        }
        if ($revision !== null && ! preg_match('/^[a-f0-9]{32}$/D', $revision)) {
            throw new SshFailure('profile');
        }
    }

    private static function validateLabel(string $label): void
    {
        if (! preg_match('/^[a-z][a-z0-9_-]{0,39}$/D', $label)) {
            throw new DomainException('Use 1–40 lowercase letters, digits, underscores or hyphens, starting with a letter.');
        }
    }

    public static function directory(): string
    {
        $base = getenv('XDG_CONFIG_HOME') ?: (getenv('HOME') ? getenv('HOME').'/.config' : '');
        $dir = rtrim(getenv('PCP_WORKER_HOME') ?: ($base ? $base.'/pcp-worker' : ''), '/');
        if (! str_starts_with($dir, '/') || preg_match('/[[:cntrl:]]/', $dir)
            || (! is_dir($dir) && ! @mkdir($dir, 0700, true) && ! is_dir($dir)) || ! self::privatePath($dir)) {
            throw new DomainException('Set PCP_WORKER_HOME to a private absolute directory owned by the worker (mode 0700).');
        }

        return $dir;
    }

    private static function privatePath(string $path): bool
    {
        clearstatcache(true, $path);
        $stat = @lstat($path);

        return $stat && ! is_link($path) && ! ($stat['mode'] & 0077) && (is_dir($path) || $stat['nlink'] === 1)
            && (! function_exists('posix_geteuid') || $stat['uid'] === posix_geteuid());
    }

    private static function path(string $label): string
    {
        self::validateLabel($label);

        return self::directory().'/'.$label.'.json';
    }

    public static function labels(): array
    {
        $files = @scandir(self::directory());
        if ($files === false) {
            throw new DomainException('Cannot list the worker directory.');
        }
        $labels = [];
        foreach ($files as $file) {
            if (str_ends_with($file, '.json')) {
                $labels[] = basename($file, '.json');
            }
        }

        return $labels;
    }

    public static function load(string $label): self
    {
        $path = self::path($label);
        if (! self::privatePath($path) || ! is_file($path)) {
            throw new SshFailure('profile');
        }
        try {
            $data = json_decode((string) @file_get_contents($path, false, null, 0, 8193), true, 4, JSON_THROW_ON_ERROR);
            if (! is_array($data) || ($data['label'] ?? null) !== $label || ! is_string($data['alias'] ?? null)
                || ! is_array($data['services'] ?? null) || ! is_array($data['applications'] ?? null)
                || ! is_string($data['revision'] ?? null)) {
                throw new SshFailure('profile');
            }

            return new self($label, $data['alias'], $data['services'], $data['applications'], $data['revision']);
        } catch (JsonException|DomainException) {
            throw new SshFailure('profile');
        }
    }

    public static function register(string $label, string $alias, array $services, array $applications): self
    {
        $profile = new self($label, $alias, $services, $applications, bin2hex(random_bytes(16)));
        $path = self::path($label);
        $body = json_encode($profile, JSON_THROW_ON_ERROR | JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES)."\n";
        // Exclusive creation keeps existing entries intact even for simultaneous installers.
        $file = @fopen($path, 'xb');
        if (! $file) {
            throw new DomainException('Cannot create profile. Check permissions or remove the existing connection first.');
        }
        try {
            if (! @chmod($path, 0600) || @fwrite($file, $body) !== strlen($body) || ! @fflush($file)) {
                throw new DomainException('Cannot write the worker profile.');
            }
            $profile->audit('add', 'ok');
        } catch (DomainException $error) {
            @unlink($path);
            throw $error;
        } finally {
            fclose($file);
        }

        return $profile;
    }

    public static function remove(string $label): void
    {
        $profile = self::load($label);
        if (! @unlink(self::path($profile->label))) {
            throw new DomainException('No private connection file could be removed.');
        }
        // A logging failure must never prevent the operator from revoking a connection.
        try {
            $profile->audit('remove', 'ok');
        } catch (SshFailure) {
            throw new DomainException('Connection removed. The audit record could not be written.');
        }
    }

    public function audit(string $operation, string $outcome, ?string $name = null, ?string $id = null): void
    {
        $target = $this->label;
        try {
            $path = self::directory().'/audit.jsonl';
        } catch (DomainException) {
            throw new SshFailure('audit');
        }
        $line = json_encode(['at' => gmdate('Y-m-d\TH:i:s\Z')] + array_filter(
            compact('target', 'operation', 'outcome', 'name', 'id')
        ), JSON_THROW_ON_ERROR)."\n";
        if (! is_file($path) && ($created = @fopen($path, 'xb'))) {
            fclose($created);
            if (! @chmod($path, 0600)) {
                throw new SshFailure('audit');
            }
        }
        if (! self::privatePath($path) || ! is_file($path) || ! ($file = @fopen($path, 'ab'))) {
            throw new SshFailure('audit');
        }
        try {
            if (! @flock($file, LOCK_EX) || @fwrite($file, $line) !== strlen($line) || ! @fflush($file)) {
                throw new SshFailure('audit');
            }
        } finally {
            fclose($file);
        }
    }
}
