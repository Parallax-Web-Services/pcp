<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('site_launches', function (Blueprint $table) {
            $table->uuid('id')->primary();
            $table->string('domain', 253)->unique();
            $table->unsignedBigInteger('operator');
            $table->json('aliases');
            $table->json('addresses');
            $table->string('node', 253);
            $table->char('token', 48);
            $table->string('release', 64)->nullable();
            $table->string('status', 24);
            $table->text('message')->nullable();
            $table->uuid('lease')->nullable();
            $table->timestamp('next_at')->nullable()->index();
            $table->timestamps();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('site_launches');
    }
};
