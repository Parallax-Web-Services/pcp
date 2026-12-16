<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        // The pilot's catalog is already in these tables. Preserve its import IDs and saved checks.
        if (! Schema::hasTable('panel_importbatch')) {
            Schema::create('panel_importbatch', function (Blueprint $table) {
                $table->char('id', 32)->primary();
                $table->string('fingerprint', 64)->unique();
                $table->json('document');
                $table->json('reviewed_checks');
                $table->dateTime('created_at');
                $table->dateTime('applied_at')->nullable();
            });
        }
        if (! Schema::hasTable('panel_site')) {
            Schema::create('panel_site', function (Blueprint $table) {
                $table->string('domain', 253)->primary();
                $table->json('aliases');
                $table->string('requested_php', 16);
                $table->dateTime('updated_at');
                $table->char('latest_import_id', 32);
                $table->foreign('latest_import_id')->references('id')->on('panel_importbatch');
            });
        }
        if (Schema::hasTable('pcp_operators')) {
            return;
        }
        DB::transaction(function () {
            Schema::create('pcp_operators', function (Blueprint $table) {
                $table->id();
                $table->string('username', 150)->unique();
                $table->string('password');
                $table->boolean('is_active');
                $table->boolean('is_staff');
                $table->rememberToken();
            });
            if (Schema::hasTable('auth_user')) {
                DB::table('auth_user')->chunkById(100, function ($users) {
                    foreach ($users as $user) {
                        DB::table('pcp_operators')->insert([
                            'username' => $user->username, 'password' => $user->password,
                            'is_active' => $user->is_active, 'is_staff' => $user->is_staff,
                        ]);
                    }
                });
            }
        });
    }
};
