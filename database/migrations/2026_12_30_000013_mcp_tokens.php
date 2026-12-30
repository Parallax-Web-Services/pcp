<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('pcp_mcp_tokens', function (Blueprint $table) {
            $table->id();
            $table->foreignId('user_id')->index()->constrained('pcp_operators')->cascadeOnDelete();
            $table->boolean('is_staff');
            $table->unsignedBigInteger('client_version')->nullable();
            $table->string('name', 80);
            $table->char('token_hash', 64)->unique();
            $table->dateTime('expires_at');
            $table->dateTime('last_used_at')->nullable();
            $table->timestamps();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('pcp_mcp_tokens');
    }
};
