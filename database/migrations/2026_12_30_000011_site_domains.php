<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        // The original host key may exist only in a receipt or an Aperture route.
        Schema::create('site_domains', function (Blueprint $table) {
            $table->string('hostname', 253)->primary();
            $table->string('site', 253)->index();
            $table->boolean('is_primary')->default(false);
        });
        DB::statement('CREATE UNIQUE INDEX site_domains_one_primary ON site_domains(site) WHERE is_primary = 1');
    }

    public function down(): void
    {
        Schema::dropIfExists('site_domains');
    }
};
