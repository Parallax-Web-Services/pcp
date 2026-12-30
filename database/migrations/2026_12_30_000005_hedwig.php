<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('hedwig_status', function (Blueprint $table) {
            $table->string('host')->primary();
            $table->unsignedBigInteger('checked');
            $table->unsignedBigInteger('journal_at')->nullable();
            $table->json('metrics');
        });
        Schema::create('hedwig_events', function (Blueprint $table) {
            $table->id();
            $table->char('fingerprint', 64)->unique();
            $table->string('host');
            $table->unsignedBigInteger('at');
            $table->string('queue', 40);
            $table->string('kind', 16);
            foreach (['sender', 'recipient'] as $role) {
                $table->string($role.'_domain')->nullable()->index();
                $table->char($role.'_hash', 64)->nullable()->index();
            }
            $table->string('message')->nullable()->index();
            $table->string('relay')->nullable();
            $table->string('reason', 20)->nullable();
            $table->string('code', 3)->nullable();
            $table->string('dsn', 10)->nullable();
            $table->unsignedBigInteger('delay_ms')->nullable();
            $table->unsignedBigInteger('size')->nullable();
            $table->index(['host', 'at']);
            $table->index(['host', 'kind', 'at']);
            $table->index(['host', 'queue', 'at']);
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('hedwig_events');
        Schema::dropIfExists('hedwig_status');
    }
};
