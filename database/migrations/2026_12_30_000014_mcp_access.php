<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::table('pcp_mcp_tokens', function (Blueprint $table) {
            $table->json('tools')->nullable();
            $table->json('sites')->nullable();
            $table->string('oauth_resource', 512)->nullable();
            $table->string('oauth_client_id', 64)->nullable();
        });
        Schema::create('pcp_mcp_events', function (Blueprint $table) {
            $table->id();
            $table->unsignedBigInteger('user_id')->index();
            $table->unsignedBigInteger('token_id')->nullable()->index();
            $table->string('event', 64);
            $table->string('target', 253)->nullable();
            $table->string('result', 32);
            $table->string('request_id', 36)->nullable();
            $table->dateTime('created_at');
            $table->index(['user_id', 'created_at']);
        });
        Schema::create('pcp_mcp_requests', function (Blueprint $table) {
            $table->uuid('id')->primary();
            $table->unsignedBigInteger('user_id')->index();
            $table->unsignedBigInteger('token_id')->index();
            $table->string('site', 253)->index();
            $table->string('domain', 253);
            $table->string('tool', 64);
            $table->json('arguments');
            $table->string('snapshot', 64);
            $table->string('state', 24)->index();
            $table->unsignedBigInteger('reviewer')->nullable();
            $table->dateTime('expires_at');
            $table->timestamps();
        });
        Schema::create('pcp_mcp_plans', function (Blueprint $table) {
            $table->unsignedBigInteger('user_id')->primary();
            $table->string('name', 80);
            $table->unsignedInteger('monthly_calls')->nullable();
            $table->unsignedInteger('max_tokens')->nullable();
            $table->dateTime('expires_at')->nullable();
            $table->timestamps();
        });
    }

    public function down(): void
    {
        foreach (['pcp_mcp_plans', 'pcp_mcp_requests', 'pcp_mcp_events'] as $name) {
            Schema::dropIfExists($name);
        }
        Schema::table('pcp_mcp_tokens', function (Blueprint $table) {
            $table->dropColumn(['tools', 'sites', 'oauth_resource', 'oauth_client_id']);
        });
    }
};
