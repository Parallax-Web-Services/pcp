<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::create('panel_branding', function (Blueprint $table) {
            $table->unsignedTinyInteger('id')->primary();
            $table->uuid('revision');
            $table->string('name', 48);
            $table->string('short_name', 18)->nullable();
            $table->string('organization', 48)->nullable();
            $table->string('welcome', 160)->nullable();
            $table->string('support_email')->nullable();
            $table->string('accent', 7);
            $table->binary('logo')->nullable();
            $table->binary('favicon')->nullable();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('panel_branding');
    }
};
