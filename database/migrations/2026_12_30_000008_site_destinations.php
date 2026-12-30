<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('cloud_nodes', function (Blueprint $table) {
            $table->string('hostname', 253)->primary();
            $table->json('addresses');
            $table->string('token_hash', 64)->nullable()->unique();
        });

        // A site can be supplied by the host inventory without a panel_site row.
        // Node names can come from a remote directory. Preserve them if a peer disappears.
        Schema::create('site_destinations', function (Blueprint $table) {
            $table->string('domain', 253)->primary();
            $table->string('node', 253)->nullable();
            $table->string('redirect', 512)->nullable();
            $table->string('title', 200)->nullable();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('site_destinations');
        Schema::dropIfExists('cloud_nodes');
    }
};
