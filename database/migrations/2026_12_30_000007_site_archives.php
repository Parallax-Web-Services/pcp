<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        // The host inventory can supply a domain without a panel_site row.
        Schema::create('site_archives', function (Blueprint $table) {
            $table->id();
            $table->string('domain', 253)->unique();
            $table->timestamp('archived_at');
            $table->foreignId('archived_by')->nullable()->constrained('pcp_operators')->nullOnDelete();
            $table->softDeletes();
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('site_archives');
    }
};
