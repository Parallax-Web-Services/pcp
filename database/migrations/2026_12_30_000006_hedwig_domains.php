<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('hedwig_keys', function (Blueprint $table) {
            $table->char('id', 32)->primary();
            $table->string('host');
            $table->text('public_key')->nullable()->unique();
        });
        Schema::create('hedwig_domains', function (Blueprint $table) {
            $table->id();
            $table->string('host');
            $table->string('domain');
            $table->string('selector', 63);
            $table->char('key_id', 32)->unique();
            $table->foreign('key_id')->references('id')->on('hedwig_keys');
            $table->unsignedBigInteger('created_by')->nullable();
            $table->timestamp('created_at');
            $table->unique(['host', 'domain']);
        });
        $host = config('hedwig.host');
        $id = bin2hex(random_bytes(16));
        DB::table('hedwig_keys')->insert(['id' => $id, 'host' => $host]);
        DB::table('hedwig_domains')->insert([
            'host' => $host, 'domain' => strtolower(rtrim(config('hedwig.domain'), '.')),
            'selector' => strtolower(config('hedwig.selector')), 'key_id' => $id, 'created_at' => now(),
        ]);
    }

    public function down(): void
    {
        Schema::dropIfExists('hedwig_domains');
        Schema::dropIfExists('hedwig_keys');
    }
};
