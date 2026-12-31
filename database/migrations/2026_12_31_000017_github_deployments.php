<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        // Sites can exist solely in the host inventory. Use the stable record name.
        Schema::create('github_deployments', function (Blueprint $table) {
            $table->uuid('id')->primary();
            $table->string('domain', 253)->unique();
            $table->string('repository', 140);
            $table->string('branch', 200);
            $table->char('head', 40);
            $table->char('attempted', 40)->nullable();
            $table->char('last_deployed', 40)->nullable();
            $table->boolean('automatic')->default(false);
            $table->timestamp('checked_at');
            $table->text('last_error')->nullable();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('github_deployments');
    }
};
