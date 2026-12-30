<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('pcp_mcp_oauth_clients', function (Blueprint $table) {
            $table->char('id', 48)->primary();
            $table->string('name', 64);
            $table->string('resource', 512);
            $table->json('redirect_uris');
            $table->dateTime('expires_at')->index();
        });

        Schema::create('pcp_mcp_oauth_codes', function (Blueprint $table) {
            $table->char('code_hash', 64)->primary();
            $table->char('client_id', 48)->index();
            $table->foreign('client_id')->references('id')->on('pcp_mcp_oauth_clients')->cascadeOnDelete();
            $table->foreignId('user_id')->index()->constrained('pcp_operators')->cascadeOnDelete();
            $table->boolean('is_staff');
            $table->unsignedBigInteger('client_version')->nullable();
            $table->string('resource', 512);
            $table->string('redirect_uri', 1024);
            $table->char('challenge', 43);
            $table->json('tools');
            $table->json('sites')->nullable();
            $table->dateTime('expires_at')->index();
            $table->foreignId('token_id')->nullable()->index()->constrained('pcp_mcp_tokens')->nullOnDelete();
            $table->dateTime('redeemed_at')->nullable();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('pcp_mcp_oauth_codes');
        Schema::dropIfExists('pcp_mcp_oauth_clients');
    }
};
