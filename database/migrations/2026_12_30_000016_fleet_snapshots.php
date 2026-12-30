<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('fleet_snapshots', function (Blueprint $table) {
            $table->string('hostname', 253)->primary();
            $table->foreign('hostname')->references('hostname')->on('cloud_nodes')->cascadeOnDelete();
            $table->string('token_hash', 64)->unique();
            $table->unsignedBigInteger('observed_at')->nullable();
            $table->json('sites')->nullable();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('fleet_snapshots');
    }
};
