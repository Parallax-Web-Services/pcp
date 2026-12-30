<?php

namespace App\Services;

use DomainException;
use Illuminate\Support\Facades\DB;

final class HedwigDomains
{
    public function query()
    {
        return DB::table('hedwig_domains as d')->join('hedwig_keys as k', 'k.id', '=', 'd.key_id')
            ->where('d.host', config('hedwig.host'))->whereColumn('d.host', 'k.host')
            ->select('d.*', 'k.public_key');
    }

    public function add(string $domain, string $selector, int $operator): int
    {
        return DB::transaction(function () use ($domain, $selector, $operator) {
            $key = $this->spares()->orderByRaw('public_key IS NULL')->first();
            $id = $key?->id ?? $this->requestKey();

            return DB::table('hedwig_domains')->insertGetId([
                'host' => config('hedwig.host'), 'domain' => $domain, 'selector' => $selector,
                'created_by' => $operator, 'created_at' => now(), 'key_id' => $id,
            ]);
        });
    }

    private function spares()
    {
        return DB::table('hedwig_keys')->where('host', config('hedwig.host'))
            ->whereNotIn('id', DB::table('hedwig_domains')->select('key_id'));
    }

    private function requestKey(): string
    {
        $id = bin2hex(random_bytes(16));
        DB::table('hedwig_keys')->insert(['id' => $id, 'host' => config('hedwig.host')]);

        return $id;
    }

    /** Only opaque IDs go to the collector. Keys can be filled once and never reassigned. */
    public function exchange(array $keys): string
    {
        if (count($keys) > 6) {
            throw new DomainException();
        }
        return DB::transaction(function () use ($keys) {
            $pool = DB::table('hedwig_keys')->where('host', config('hedwig.host'));
            foreach ($keys as $id => $value) {
                if (!preg_match('/^[0-9a-f]{32}$/D', $id) || !is_string($value) || strlen($value) > 512
                    || !preg_match('~^[a-zA-Z0-9+/]+={0,2}$~D', $value)) {
                    throw new DomainException();
                }
                $public = openssl_pkey_get_public("-----BEGIN PUBLIC KEY-----\n".chunk_split($value, 64, "\n")."-----END PUBLIC KEY-----\n");
                $info = $public ? openssl_pkey_get_details($public) : false;
                if (!$info || $info['type'] !== OPENSSL_KEYTYPE_RSA || $info['bits'] !== 2048
                    || base64_encode(base64_decode($value, true)) !== $value
                    || !str_contains($info['key'], chunk_split($value, 64, "\n"))) {
                    throw new DomainException();
                }
                (clone $pool)->where('id', $id)->whereNull('public_key')->update(['public_key' => $value]);
            }
            // Pre-provision enough spare keys to show DNS instructions immediately.
            for ($i = $this->spares()->count(); $i < 3; $i++) {
                $this->requestKey();
            }
            return $pool->whereNull('public_key')->orderByDesc('rowid')->limit(6)->pluck('id')->implode(',');
        });
    }
}
