<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        DB::transaction(function () {
            $origin = collect(Schema::getColumns('panel_site'))->firstWhere('name', 'latest_import_id');
            if ($origin['nullable']) {
                return;
            }
            $count = DB::table('panel_site')->count();
            Schema::table('panel_site', function (Blueprint $table) {
                $table->char('latest_import_id', 32)->nullable()->change();
            });
            if (DB::table('panel_site')->count() !== $count || DB::select('PRAGMA foreign_key_check(panel_site)')) {
                throw new RuntimeException('The site directory upgrade failed its integrity check.');
            }
        });
    }

    public function down(): void
    {
        if (DB::table('panel_site')->whereNull('latest_import_id')->exists()) {
            throw new RuntimeException('Sites created directly in PCP still use this schema.');
        }

        Schema::table('panel_site', function (Blueprint $table) {
            $table->char('latest_import_id', 32)->nullable(false)->change();
        });
    }
};
